"""The canonical ledger. Every table is seller-scoped and protected by forced RLS."""

from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk
from kita.models.enums import (
    ChannelKind,
    EventType,
    OrderStatus,
    PaymentMethod,
    PayoutDestination,
    check_in,
)


def seller_fk() -> Mapped[UUID]:
    return mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"), index=True)


class Channel(UUIDPk, Timestamps, Base):
    __tablename__ = "channels"
    __table_args__ = (CheckConstraint(check_in("kind", ChannelKind), name="kind"),)

    seller_id: Mapped[UUID] = seller_fk()
    kind: Mapped[str] = mapped_column(String(20))
    display_name: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="active", server_default="active")
    credentials: Mapped[str | None] = mapped_column(default=None)  # Fernet-encrypted JSON
    sync_cursor: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    last_synced_at: Mapped[datetime | None] = mapped_column(default=None)
    last_error: Mapped[str | None] = mapped_column(default=None)


class Product(UUIDPk, Base):
    __tablename__ = "products"

    seller_id: Mapped[UUID] = seller_fk()
    name: Mapped[str] = mapped_column(String(300))
    sku_base: Mapped[str] = mapped_column(String(80))


class Listing(UUIDPk, Base):
    __tablename__ = "listings"
    __table_args__ = (UniqueConstraint("channel_id", "external_id"),)

    seller_id: Mapped[UUID] = seller_fk()
    channel_id: Mapped[UUID] = mapped_column(ForeignKey("kita.channels.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(500))
    sku: Mapped[str] = mapped_column(String(120))
    price_centavos: Mapped[int] = mapped_column(BigInteger)


class Order(UUIDPk, Base):
    __tablename__ = "orders"
    __table_args__ = (
        UniqueConstraint("channel_id", "external_id"),
        CheckConstraint(check_in("status", OrderStatus), name="status"),
        CheckConstraint(check_in("payment_method", PaymentMethod), name="payment_method"),
        Index("ix_orders_seller_placed_on", "seller_id", "placed_on"),
    )

    seller_id: Mapped[UUID] = seller_fk()
    channel_id: Mapped[UUID] = mapped_column(ForeignKey("kita.channels.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(120))
    placed_at: Mapped[datetime]
    placed_on: Mapped[date]
    delivered_on: Mapped[date | None]
    completed_on: Mapped[date | None]
    status: Mapped[str] = mapped_column(String(20))
    payment_method: Mapped[str] = mapped_column(String(10))
    gross_centavos: Mapped[int] = mapped_column(BigInteger)
    platform_voucher_centavos: Mapped[int] = mapped_column(BigInteger, default=0)


class OrderLine(UUIDPk, Base):
    __tablename__ = "order_lines"
    __table_args__ = (CheckConstraint("qty > 0", name="qty_positive"),)

    seller_id: Mapped[UUID] = seller_fk()
    order_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.orders.id", ondelete="CASCADE"), index=True
    )
    listing_id: Mapped[UUID] = mapped_column(ForeignKey("kita.listings.id", ondelete="CASCADE"))
    qty: Mapped[int]
    unit_price_centavos: Mapped[int] = mapped_column(BigInteger)


class Payout(UUIDPk, Base):
    __tablename__ = "payouts"
    __table_args__ = (
        UniqueConstraint("channel_id", "external_id"),
        CheckConstraint(check_in("destination", PayoutDestination), name="destination"),
    )

    seller_id: Mapped[UUID] = seller_fk()
    channel_id: Mapped[UUID] = mapped_column(ForeignKey("kita.channels.id", ondelete="CASCADE"))
    external_id: Mapped[str] = mapped_column(String(120))
    paid_on: Mapped[date]
    amount_centavos: Mapped[int] = mapped_column(BigInteger)
    destination: Mapped[str] = mapped_column(String(10))
    reference: Mapped[str] = mapped_column(String(120))


class MoneyEvent(UUIDPk, Base):
    __tablename__ = "money_events"
    __table_args__ = (
        UniqueConstraint("channel_id", "external_key"),
        CheckConstraint(check_in("type", EventType), name="type"),
        Index("ix_money_events_seller_day", "seller_id", "occurred_on", "id"),
    )

    seller_id: Mapped[UUID] = seller_fk()
    channel_id: Mapped[UUID] = mapped_column(ForeignKey("kita.channels.id", ondelete="CASCADE"))
    order_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.orders.id", ondelete="CASCADE"), index=True
    )
    payout_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.payouts.id", ondelete="SET NULL"), index=True
    )
    type: Mapped[str] = mapped_column(String(30))
    amount_centavos: Mapped[int] = mapped_column(BigInteger)
    occurred_on: Mapped[date]
    external_key: Mapped[str] = mapped_column(String(200))
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")


class BankTransaction(UUIDPk, Base):
    __tablename__ = "bank_transactions"
    __table_args__ = (
        UniqueConstraint("seller_id", "account", "external_key"),
        CheckConstraint(check_in("account", PayoutDestination), name="account"),
    )

    seller_id: Mapped[UUID] = seller_fk()
    account: Mapped[str] = mapped_column(String(10))
    posted_on: Mapped[date]
    amount_centavos: Mapped[int] = mapped_column(BigInteger)
    description: Mapped[str] = mapped_column(String(300))
    reference: Mapped[str | None] = mapped_column(String(120))
    external_key: Mapped[str] = mapped_column(String(200))


SELLER_TABLES = (
    "channels",
    "products",
    "listings",
    "orders",
    "order_lines",
    "payouts",
    "money_events",
    "bank_transactions",
)
