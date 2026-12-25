"""API response models. All amounts are integer centavos."""

from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel


class ChannelOut(BaseModel):
    id: UUID
    kind: str
    display_name: str
    status: str


class ChannelAmount(BaseModel):
    channel_id: UUID
    kind: str
    display_name: str
    amount: int


class OverviewOut(BaseModel):
    month: str
    gross_sales: int
    seller_vouchers: int
    commission: int
    fees: int
    shipping: int
    refunds: int
    withholding: int
    other: int
    net: int
    received: int
    owed_by_channel: list[ChannelAmount]
    latest_month_with_data: str | None
    open_exceptions: int = 0


class EventOut(BaseModel):
    id: UUID
    occurred_on: date
    channel_id: UUID
    channel_kind: str
    type: str
    amount: int
    order_id: UUID | None
    order_external_id: str | None
    payout_id: UUID | None
    detail: str | None = None  # the platform's own name, for lines Kita has no category for


class EventPage(BaseModel):
    items: list[EventOut]
    next_cursor: str | None


class LineOut(BaseModel):
    title: str
    sku: str
    qty: int
    unit_price: int


class PayoutOut(BaseModel):
    id: UUID
    external_id: str
    paid_on: date
    amount: int
    destination: str


class OrderDetailOut(BaseModel):
    id: UUID
    external_id: str
    channel_kind: str
    placed_at: datetime
    placed_on: date
    delivered_on: date | None
    completed_on: date | None
    status: str
    payment_method: str
    gross: int
    platform_voucher: int
    lines: list[LineOut]
    events: list[EventOut]
    payouts: list[PayoutOut]
