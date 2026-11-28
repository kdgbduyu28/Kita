from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk


class ExceptionRow(UUIDPk, Timestamps, Base):
    """One problem found by reconciliation, waiting for the seller to look at it."""

    __tablename__ = "exceptions"
    __table_args__ = (UniqueConstraint("seller_id", "kind", "key"),)

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(40))
    key: Mapped[str] = mapped_column(String(200))
    severity: Mapped[str] = mapped_column(String(10))
    status: Mapped[str] = mapped_column(String(10), default="open")
    title: Mapped[str] = mapped_column(String(300))
    amount_centavos: Mapped[int] = mapped_column(BigInteger, default=0)
    channel_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.channels.id", ondelete="CASCADE")
    )
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    explanation: Mapped[str | None]
    explanation_method: Mapped[str | None] = mapped_column(String(10))
    explanation_route: Mapped[str | None] = mapped_column(String(80))
    detected_on: Mapped[date]
    resolved_at: Mapped[datetime | None]
    resolution_note: Mapped[str | None]


class PayoutDepositMatch(UUIDPk, Base):
    __tablename__ = "payout_deposit_matches"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    payout_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.payouts.id", ondelete="CASCADE"), unique=True
    )
    bank_txn_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.bank_transactions.id", ondelete="CASCADE")
    )
    method: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
