from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, LargeBinary, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk


class TaxCertificate(UUIDPk, Timestamps, Base):
    """A BIR Form 2307 the seller received from a platform for one quarter."""

    __tablename__ = "tax_certificates"
    __table_args__ = (UniqueConstraint("seller_id", "sha256"),)

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    channel_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.channels.id", ondelete="SET NULL")
    )
    period: Mapped[str | None] = mapped_column(String(7))  # YYYY-Qn
    payor_name: Mapped[str | None] = mapped_column(String(200))
    payor_tin: Mapped[str | None] = mapped_column(String(20))
    payee_tin: Mapped[str | None] = mapped_column(String(20))
    income_payment_centavos: Mapped[int | None] = mapped_column(BigInteger)
    tax_withheld_centavos: Mapped[int | None] = mapped_column(BigInteger)
    atc: Mapped[str | None] = mapped_column(String(10))
    filename: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    extraction: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    method: Mapped[str] = mapped_column(String(10))
    route: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(15), default="needs_review")
