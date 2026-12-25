"""Ledger reads: keyset-paginated events and one order with everything attached to it."""

import base64
import binascii
from datetime import date
from uuid import UUID

from sqlalchemy import Select, and_, or_, select
from sqlalchemy.orm import Session

from kita.api.schemas import EventOut, EventPage, LineOut, OrderDetailOut, PayoutOut
from kita.models import Channel, Listing, MoneyEvent, Order, OrderLine, Payout


def encode_cursor(occurred_on: date, event_id: UUID) -> str:
    return base64.urlsafe_b64encode(f"{occurred_on.isoformat()}|{event_id}".encode()).decode()


def decode_cursor(cursor: str) -> tuple[date, UUID]:
    try:
        day, eid = base64.urlsafe_b64decode(cursor.encode()).decode().split("|")
        return date.fromisoformat(day), UUID(eid)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise ValueError("bad cursor") from exc


def _event_select() -> Select[MoneyEvent, str, str]:
    return (
        select(MoneyEvent, Channel.kind, Order.external_id)
        .join(Channel, Channel.id == MoneyEvent.channel_id)
        .outerjoin(Order, Order.id == MoneyEvent.order_id)
    )


def _event_out(e: MoneyEvent, kind: str, order_ext: str | None) -> EventOut:
    return EventOut(
        id=e.id,
        occurred_on=e.occurred_on,
        channel_id=e.channel_id,
        channel_kind=kind,
        type=e.type,
        amount=e.amount_centavos,
        order_id=e.order_id,
        order_external_id=order_ext,
        payout_id=e.payout_id,
        detail=(e.meta or {}).get("detail"),
    )


def list_events(
    db: Session,
    *,
    channel_id: UUID | None = None,
    types: list[str] | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    order_id: UUID | None = None,
    cursor: str | None = None,
    limit: int = 50,
) -> EventPage:
    q = _event_select()
    if channel_id:
        q = q.where(MoneyEvent.channel_id == channel_id)
    if types:
        q = q.where(MoneyEvent.type.in_(types))
    if date_from:
        q = q.where(MoneyEvent.occurred_on >= date_from)
    if date_to:
        q = q.where(MoneyEvent.occurred_on <= date_to)
    if order_id:
        q = q.where(MoneyEvent.order_id == order_id)
    if cursor:
        day, eid = decode_cursor(cursor)
        q = q.where(
            or_(
                MoneyEvent.occurred_on < day,
                and_(MoneyEvent.occurred_on == day, MoneyEvent.id < eid),
            )
        )
    rows = db.execute(
        q.order_by(MoneyEvent.occurred_on.desc(), MoneyEvent.id.desc()).limit(limit + 1)
    ).all()
    items = [_event_out(*r) for r in rows[:limit]]
    next_cursor = None
    if len(rows) > limit:
        last = items[-1]
        next_cursor = encode_cursor(last.occurred_on, last.id)
    return EventPage(items=items, next_cursor=next_cursor)


def order_detail(db: Session, order_id: UUID) -> OrderDetailOut | None:
    row = db.execute(
        select(Order, Channel.kind)
        .join(Channel, Channel.id == Order.channel_id)
        .where(Order.id == order_id)
    ).first()
    if row is None:
        return None
    order, kind = row
    lines = db.execute(
        select(OrderLine, Listing.title, Listing.sku)
        .join(Listing, Listing.id == OrderLine.listing_id)
        .where(OrderLine.order_id == order_id)
    ).all()
    events = [
        _event_out(*r)
        for r in db.execute(
            _event_select()
            .where(MoneyEvent.order_id == order_id)
            .order_by(MoneyEvent.occurred_on, MoneyEvent.type)
        ).all()
    ]
    payout_ids = {e.payout_id for e in events if e.payout_id}
    payouts = (
        db.scalars(select(Payout).where(Payout.id.in_(payout_ids)).order_by(Payout.paid_on)).all()
        if payout_ids
        else []
    )
    return OrderDetailOut(
        id=order.id,
        external_id=order.external_id,
        channel_kind=kind,
        placed_at=order.placed_at,
        placed_on=order.placed_on,
        delivered_on=order.delivered_on,
        completed_on=order.completed_on,
        status=order.status,
        payment_method=order.payment_method,
        gross=order.gross_centavos,
        platform_voucher=order.platform_voucher_centavos,
        lines=[
            LineOut(title=t, sku=s, qty=ln.qty, unit_price=ln.unit_price_centavos)
            for ln, t, s in lines
        ],
        events=events,
        payouts=[
            PayoutOut(
                id=p.id,
                external_id=p.external_id,
                paid_on=p.paid_on,
                amount=p.amount_centavos,
                destination=p.destination,
            )
            for p in payouts
        ],
    )
