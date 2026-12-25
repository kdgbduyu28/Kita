"""Record settled marketplace transactions once, whether a report or the live sync came first.

A report row and an API transaction are the same settlement when they name the same order (or
adjustment) number in the same channel and either

- their net amounts are equal, or
- they are both the order's sale, or both a later change to it, at most NEAR_DAYS apart.

Equal net: the report's events stay exactly as the seller confirmed them and only gain the
transaction id and payout. Different net: the platform's figures replace the report's. A
settlement that matches nothing (a refund the report didn't cover) is added. Uploading a report
after syncing applies the same rule and skips the rows already there.
"""

from collections import defaultdict
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from kita.connectors.base import NSettlement
from kita.models import Channel, MoneyEvent, Order, Payout

NEAR_DAYS = 3  # reports and statements can date one settlement a day or two apart


@dataclass(frozen=True)
class Shape:
    day: date
    net: int
    has_sale: bool

    def distance(self, other: "Shape") -> tuple[bool, int] | None:
        """How well two records of one order match (smaller is better), or None if they don't."""
        days = abs((self.day - other.day).days)
        if self.net == other.net or (self.has_sale == other.has_sale and days <= NEAR_DAYS):
            return self.net != other.net, days
        return None


def _shape(events: Collection[MoneyEvent]) -> Shape:
    return Shape(min(e.occurred_on for e in events), sum(e.amount_centavos for e in events),
                 any(e.type == "sale" for e in events))


def lock_channel(db: Session, channel_id: UUID) -> Channel | None:
    """Reload the channel and hold it until commit, so syncs, token renewals and report imports
    of one channel take turns. FOR NO KEY UPDATE: inserts that reference the channel still work."""
    return db.scalar(select(Channel).where(Channel.id == channel_id)
                     .with_for_update(key_share=True).execution_options(populate_existing=True))


def _by_transaction(db: Session, channel_id: UUID, ids: Collection[str]
                    ) -> dict[str, list[MoneyEvent]]:
    found: defaultdict[str, list[MoneyEvent]] = defaultdict(list)
    for e in db.scalars(select(MoneyEvent).where(
            MoneyEvent.channel_id == channel_id, MoneyEvent.meta["txn"].astext.in_(ids))):
        found[e.meta["txn"]].append(e)
    return found


def _report_groups(db: Session, channel_id: UUID, refs: Collection[str]
                   ) -> dict[str, list[list[MoneyEvent]]]:
    """Events a report import recorded and no transaction has claimed, per number and date."""
    groups: defaultdict[tuple[str, date], list[MoneyEvent]] = defaultdict(list)
    for e, ref in db.execute(
        select(MoneyEvent, Order.external_id).join(Order, Order.id == MoneyEvent.order_id).where(
            MoneyEvent.channel_id == channel_id, Order.external_id.in_(refs),
            MoneyEvent.meta["txn"].astext.is_(None))
    ).all():
        groups[(ref, e.occurred_on)].append(e)
    out: defaultdict[str, list[list[MoneyEvent]]] = defaultdict(list)
    for (ref, _), events in groups.items():
        out[ref].append(events)
    return out


def _external_ids(db: Session, model: Any, channel_id: UUID, ids: Collection[str]
                  ) -> dict[str, UUID]:
    if not ids:
        return {}
    return dict(db.execute(select(model.external_id, model.id).where(
        model.channel_id == channel_id, model.external_id.in_(ids))).all())


def record_settlements(db: Session, channel: Channel, items: list[NSettlement]) -> tuple[int, int]:
    """Returns (events added, events already there)."""
    cid = channel.id
    stored = _by_transaction(db, cid, {s.transaction_id for s in items})
    reports = _report_groups(db, cid, {s.ref for s in items})
    orders = _external_ids(db, Order, cid, {
        s.order_external_id for s in items if s.order_external_id})
    payouts = _external_ids(db, Payout, cid, {
        s.payout_external_id for s in items if s.payout_external_id})
    created = seen = 0
    for s in items:
        link = {"txn": s.transaction_id, "ref": s.ref, "statement": s.statement_id,
                "payment": s.payout_external_id}
        order_id = orders.get(s.order_external_id or "")
        payout_id = payouts.get(s.payout_external_id or "")
        shape = Shape(s.settled_on, s.net_centavos, any(p.type == "sale" for p in s.parts))

        current = stored.get(s.transaction_id, [])
        if not current:
            scored = [(d, i) for i, g in enumerate(reports.get(s.ref, []))
                      if (d := shape.distance(_shape(g))) is not None]
            if scored:
                current = reports[s.ref].pop(min(scored)[1])
        from_report = bool(current) and all(e.meta.get("source") != "sync" for e in current)
        if from_report and _shape(current).net == s.net_centavos:
            for e in current:
                e.meta = {**e.meta, **link}
                e.payout_id = payout_id or e.payout_id
                e.order_id = order_id or e.order_id
            seen += len(current)
            continue

        wanted = {f"tt:{s.transaction_id}:{p.key}": p for p in s.parts}
        for e in current:
            part = wanted.pop(e.external_key, None)
            if part is None:
                db.delete(e)
                continue
            e.type, e.amount_centavos, e.occurred_on = part.type, part.amount_centavos, s.settled_on
            e.order_id, e.payout_id = order_id, payout_id or e.payout_id
            e.meta = {"source": "sync", **link, "fields": part.fields, "detail": part.detail}
            seen += 1
        for key, part in wanted.items():
            db.add(MoneyEvent(
                seller_id=channel.seller_id, channel_id=cid, order_id=order_id,
                payout_id=payout_id, type=part.type, amount_centavos=part.amount_centavos,
                occurred_on=s.settled_on, external_key=key,
                meta={"source": "sync", **link, "fields": part.fields, "detail": part.detail}))
            created += 1
    db.flush()
    return created, seen


def link_payouts(db: Session, channel: Channel, external_ids: Collection[str]) -> None:
    """Attach the events of each payment's statements to its payout."""
    for ext, payout_id in _external_ids(db, Payout, channel.id, external_ids).items():
        db.execute(
            update(MoneyEvent).where(
                MoneyEvent.channel_id == channel.id, MoneyEvent.payout_id.is_(None),
                MoneyEvent.meta["payment"].astext == ext)
            .values(payout_id=payout_id).execution_options(synchronize_session=False))


def synced_rows(db: Session, channel: Channel, rows: Iterable[tuple[str, date, int, bool]]
                ) -> set[int]:
    """Which report rows (number, date, net, has a sale) the live sync already recorded."""
    lock_channel(db, channel.id)
    rows = list(rows)
    refs = {r[0] for r in rows}
    groups: defaultdict[tuple[str, str], list[MoneyEvent]] = defaultdict(list)
    for e in db.scalars(select(MoneyEvent).where(
            MoneyEvent.channel_id == channel.id, MoneyEvent.meta["ref"].astext.in_(refs))):
        groups[(e.meta["ref"], e.meta["txn"])].append(e)
    known: defaultdict[str, list[Shape]] = defaultdict(list)
    for (ref, _), events in groups.items():
        known[ref].append(_shape(events))
    return {
        i for i, (ref, day, net, has_sale) in enumerate(rows)
        if any(s.distance(Shape(day, net, has_sale)) is not None for s in known.get(ref, []))
    }
