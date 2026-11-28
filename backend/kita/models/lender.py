from datetime import date, datetime
from uuid import UUID

from sqlalchemy import BigInteger, ForeignKey, LargeBinary, String, func
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk


class Forecast(UUIDPk, Base):
    __tablename__ = "forecasts"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    channel_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.channels.id", ondelete="CASCADE")
    )
    week_start: Mapped[date]
    p10: Mapped[int] = mapped_column(BigInteger)
    p50: Mapped[int] = mapped_column(BigInteger)
    p90: Mapped[int] = mapped_column(BigInteger)
    model: Mapped[str] = mapped_column(String(40))
    mape: Mapped[float | None]
    computed_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ShareLink(UUIDPk, Timestamps, Base):
    __tablename__ = "share_links"

    token_hash: Mapped[bytes] = mapped_column(LargeBinary, unique=True)
    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(120))
    months: Mapped[int] = mapped_column(default=6)
    include_forecast: Mapped[bool] = mapped_column(default=True)
    expires_at: Mapped[datetime]
    revoked: Mapped[bool] = mapped_column(default=False)


class ShareView(UUIDPk, Base):
    __tablename__ = "share_views"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    link_id: Mapped[UUID] = mapped_column(ForeignKey("kita.share_links.id", ondelete="CASCADE"))
    viewed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(200))
    format: Mapped[str] = mapped_column(String(5), default="json")
