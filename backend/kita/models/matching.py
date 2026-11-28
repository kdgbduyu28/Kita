from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk


class ListingProductMatch(UUIDPk, Timestamps, Base):
    __tablename__ = "listing_product_matches"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    listing_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.listings.id", ondelete="CASCADE"), unique=True
    )
    product_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.products.id", ondelete="CASCADE")
    )
    confidence: Mapped[float]
    method: Mapped[str] = mapped_column(String(10))
    route: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(10))
    reason: Mapped[str | None]
    candidates: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
