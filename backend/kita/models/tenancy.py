from datetime import datetime
from uuid import UUID

from sqlalchemy import ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk


class Seller(UUIDPk, Timestamps, Base):
    __tablename__ = "sellers"

    slug: Mapped[str] = mapped_column(String(80), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    tin_registered: Mapped[bool] = mapped_column(default=False)
    withholding_exempt: Mapped[bool] = mapped_column(default=False)


class User(UUIDPk, Timestamps, Base):
    __tablename__ = "users"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    password_hash: Mapped[str]
    is_demo: Mapped[bool] = mapped_column(default=False)


class AuthSession(Timestamps, Base):
    __tablename__ = "auth_sessions"

    token_hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.users.id", ondelete="CASCADE"), index=True
    )
    csrf_token: Mapped[str]
    expires_at: Mapped[datetime]
