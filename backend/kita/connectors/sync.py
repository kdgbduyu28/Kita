"""Run one incremental sync of a channel: page through, normalize, upsert idempotently."""

import hashlib
import time
from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from kita.connectors.base import (
    Batch,
    Connector,
    ConnectorError,
    NEvent,
    NOrder,
    RetryableError,
    with_retries,
)
from kita.connectors.settlements import link_payouts, record_settlements
from kita.imports.importer import known_spellings
from kita.models import Channel, Listing, MoneyEvent, Order, OrderLine, Payout, SyncRun
from kita.timeutil import manila_date

MAX_PAGES = 50


def _ids(db: Session, model: Any, channel_id: UUID, external_ids: set[str]) -> dict[str, UUID]:
    if not external_ids:
        return {}
    return dict(db.execute(select(model.external_id, model.id).where(
        model.channel_id == channel_id, model.external_id.in_(external_ids))).all())


def _completed_on(o: NOrder) -> date | None:
    return manila_date(o.placed_at) if o.status == "completed" else None


def _adopt_earlier(db: Session, channel: Channel, events: list[NEvent]) -> None:
    """Payments used to be keyed by order reference and dated in UTC. Give those rows the key,
    date and fee of the payment they came from, so reading it again doesn't count it twice."""
    old_keys = {e.external_key: f"{e.order_external_id}:{e.type}" for e in events}
    held = {m.external_key: m for m in db.scalars(select(MoneyEvent).where(
        MoneyEvent.channel_id == channel.id,
        MoneyEvent.external_key.in_({*old_keys, *old_keys.values()})))}
    adopted: set[str] = set()  # payments whose sale was found, so their fee is theirs too
    for e in sorted(events, key=lambda e: e.type != "sale"):
        payment = e.external_key.rsplit(":", 1)[0]
        row = held.get(old_keys[e.external_key])
        if row is None or row.meta.get("source") != "sync":
            continue
        if e.external_key in held and held[e.external_key] is not row:
            continue
        if e.type == "sale":
            if row.amount_centavos != e.amount_centavos:
                continue
            adopted.add(payment)
        elif payment not in adopted:
            continue
        del held[old_keys[e.external_key]]
        row.external_key, row.occurred_on = e.external_key, e.occurred_on
        row.amount_centavos = e.amount_centavos
        held[e.external_key] = row
    db.flush()


def _plain_order_numbers(db: Session, channel: Channel, numbers: set[str]) -> None:
    """Older report imports kept numbers as '123, ="123" or 123.00. Give those orders the plain
    number the platform uses, so their sales are recognised and not counted a second time."""
    for plain, names in known_spellings(db, channel, numbers).items():
        if len(names) > 1 or names == [plain]:
            continue  # under two numbers it isn't clear which is right: leave both
        order = db.scalars(select(Order).where(
            Order.channel_id == channel.id, Order.external_id == names[0])).one()
        order.external_id = plain
        for e in db.scalars(select(MoneyEvent).where(MoneyEvent.order_id == order.id)):
            if e.external_key.startswith(f"{names[0]}:"):
                e.external_key = plain + e.external_key[len(names[0]):]
    db.flush()


def upsert_batch(db: Session, channel: Channel, batch: Batch) -> tuple[int, int]:
    """Insert what's new; skip what's already there. Returns (created, duplicates)."""
    created = dupes = 0
    sid, cid = channel.seller_id, channel.id
    if channel.kind == "tiktok":
        _plain_order_numbers(db, channel, {o.external_id for o in batch.orders} | {
            s.order_external_id for s in batch.settlements if s.order_external_id})

    for p in batch.payouts:
        r = db.execute(pg_insert(Payout).values(
            seller_id=sid, channel_id=cid, external_id=p.external_id, paid_on=p.paid_on,
            amount_centavos=p.amount_centavos, destination=p.destination, reference=p.reference,
        ).on_conflict_do_nothing(index_elements=["channel_id", "external_id"]).returning(Payout.id))
        is_new = r.scalar() is not None
        created, dupes = (created + 1, dupes) if is_new else (created, dupes + 1)
        if not is_new and channel.kind == "paymongo":  # may have been saved before it was deposited
            db.execute(update(Payout).where(
                Payout.channel_id == cid, Payout.external_id == p.external_id,
            ).values(paid_on=p.paid_on, amount_centavos=p.amount_centavos, reference=p.reference))

    for o in batch.orders:
        r = db.execute(pg_insert(Order).values(
            seller_id=sid, channel_id=cid, external_id=o.external_id, placed_at=o.placed_at,
            placed_on=manila_date(o.placed_at), status=o.status, payment_method=o.payment_method,
            gross_centavos=o.gross_centavos, platform_voucher_centavos=0,
            completed_on=_completed_on(o),
        ).on_conflict_do_nothing(index_elements=["channel_id", "external_id"]).returning(Order.id))
        order_id = r.scalar()
        if order_id is None:
            dupes += 1
            if channel.kind == "shopify":  # read again because it was paid, cancelled or refunded
                db.execute(update(Order).where(
                    Order.channel_id == cid, Order.external_id == o.external_id,
                ).values(status=o.status, gross_centavos=o.gross_centavos,
                         completed_on=_completed_on(o)))
            continue
        created += 1
        for sku, title, qty, unit in o.lines:
            ext = sku or "t:" + hashlib.sha1(title.encode()).hexdigest()[:16]
            db.execute(pg_insert(Listing).values(
                seller_id=sid, channel_id=cid, external_id=ext, title=title[:500], sku=sku,
                price_centavos=unit,
            ).on_conflict_do_nothing(index_elements=["channel_id", "external_id"]))
            listing_id = db.scalar(select(Listing.id).where(
                Listing.channel_id == cid, Listing.external_id == ext))
            db.add(OrderLine(seller_id=sid, order_id=order_id, listing_id=listing_id, qty=qty,
                             unit_price_centavos=unit))

    order_refs = {e.order_external_id for e in batch.events if e.order_external_id}
    orders = _ids(db, Order, cid, order_refs)
    payouts = _ids(db, Payout, cid, {e.payout_external_id for e in batch.events
                                     if e.payout_external_id})
    if channel.kind in ("paymongo", "xendit"):
        _adopt_earlier(db, channel, batch.events)
    for e in batch.events:
        r = db.execute(pg_insert(MoneyEvent).values(
            seller_id=sid, channel_id=cid, order_id=orders.get(e.order_external_id or ""),
            payout_id=payouts.get(e.payout_external_id or ""), type=e.type,
            amount_centavos=e.amount_centavos, occurred_on=e.occurred_on,
            external_key=e.external_key, meta={"source": "sync"},
        ).on_conflict_do_nothing(index_elements=["channel_id", "external_key"])
            .returning(MoneyEvent.id))
        created, dupes = (created + 1, dupes) if r.scalar() else (created, dupes + 1)
    db.flush()
    if batch.settlements:
        new, seen = record_settlements(db, channel, batch.settlements)
        created, dupes = created + new, dupes + seen
    if channel.kind == "tiktok" and batch.payouts:
        link_payouts(db, channel, {p.external_id for p in batch.payouts})
    return created, dupes


def sync_channel(
    db: Session, channel: Channel, connector: Connector, *,
    max_pages: int = MAX_PAGES, sleep: Callable[[float], None] = time.sleep,
) -> SyncRun:
    run = SyncRun(seller_id=channel.seller_id, channel_id=channel.id,
                  cursor_before=dict(channel.sync_cursor or {}))
    db.add(run)
    db.flush()
    cursor = dict(channel.sync_cursor or {})
    try:
        for _ in range(max_pages):
            page, retries = with_retries(lambda c=cursor: connector.fetch(c), sleep=sleep)
            run.retries += retries
            run.pages += 1
            run.fetched += len(page.items)
            with db.begin_nested():
                created, dupes = upsert_batch(db, channel, connector.normalize(page.items))
                run.created += created
                run.duplicates += dupes
                # Save the cursor with the page, so a crash resumes from here.
                channel.sync_cursor = cursor = page.next_cursor
            if not page.has_more:
                break
        run.status = "ok"
        channel.last_error = None
        channel.last_synced_at = datetime.now(UTC)
    except (ConnectorError, RetryableError) as exc:
        run.status = "failed"
        run.error = str(exc)[:1000]
        channel.last_error = run.error
    run.finished_at = datetime.now(UTC)
    run.cursor_after = dict(channel.sync_cursor or {})
    db.flush()
    return run


def build_connector(kind: str, creds: dict[str, str]) -> Connector:
    if kind == "paymongo":
        from kita.connectors.paymongo import PayMongoConnector

        return PayMongoConnector(creds["secret_key"])
    if kind == "xendit":
        from kita.connectors.xendit import XenditConnector

        return XenditConnector(creds["secret_key"])
    if kind == "shopify":
        from kita.connectors.shopify import ShopifyConnector

        return ShopifyConnector(creds["shop"], creds["token"])
    raise ConnectorError(f"no live connector for {kind}")
