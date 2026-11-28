from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from sqlalchemy import select

from kita.api.schemas import ChannelOut, EventPage, OrderDetailOut
from kita.auth.deps import SellerDB
from kita.domain.ledger_queries import list_events, order_detail
from kita.models import Channel
from kita.models.enums import EventType

router = APIRouter(tags=["ledger"])


@router.get("/channels")
def channels(db: SellerDB) -> list[ChannelOut]:
    rows = db.scalars(select(Channel).order_by(Channel.created_at, Channel.display_name)).all()
    return [
        ChannelOut(id=c.id, kind=c.kind, display_name=c.display_name, status=c.status)
        for c in rows
    ]


@router.get("/ledger/events")
def ledger_events(
    db: SellerDB,
    channel_id: UUID | None = None,
    type: Annotated[list[EventType] | None, Query()] = None,  # noqa: A002
    date_from: date | None = None,
    date_to: date | None = None,
    order_id: UUID | None = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EventPage:
    try:
        return list_events(
            db,
            channel_id=channel_id,
            types=[t.value for t in type] if type else None,
            date_from=date_from,
            date_to=date_to,
            order_id=order_id,
            cursor=cursor,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/orders/{order_id}")
def get_order(db: SellerDB, order_id: UUID) -> OrderDetailOut:
    detail = order_detail(db, order_id)
    if detail is None:
        # Same answer whether the order is missing or belongs to another seller (RLS hides it).
        raise HTTPException(404, "order not found")
    return detail
