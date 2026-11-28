from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import ForeignKey, LargeBinary, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk


class Import(UUIDPk, Timestamps, Base):
    __tablename__ = "imports"
    __table_args__ = (UniqueConstraint("seller_id", "sha256"),)

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    channel_id: Mapped[UUID] = mapped_column(ForeignKey("kita.channels.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(300))
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary)
    source: Mapped[str] = mapped_column(String(10), default="upload")
    status: Mapped[str] = mapped_column(String(20), default="needs_review")
    mapping: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    rows_total: Mapped[int] = mapped_column(default=0)
    rows_imported: Mapped[int] = mapped_column(default=0)
    rows_rejected: Mapped[int] = mapped_column(default=0)
    rejected: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    error: Mapped[str | None]


class ColumnMappingRow(UUIDPk, Base):
    __tablename__ = "column_mappings"
    __table_args__ = (UniqueConstraint("seller_id", "channel_kind", "fingerprint"),)

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    channel_kind: Mapped[str] = mapped_column(String(20))
    fingerprint: Mapped[str] = mapped_column(String(64))
    mapping: Mapped[dict[str, Any]] = mapped_column(JSONB)
    confirmed: Mapped[bool] = mapped_column(default=False)


class LLMCall(UUIDPk, Base):
    """Metadata of one model call. Never holds prompt text or seller data."""

    __tablename__ = "llm_calls"

    task: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(20))
    model: Mapped[str] = mapped_column(String(80))
    prompt_version: Mapped[str] = mapped_column(String(20))
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    latency_ms: Mapped[int] = mapped_column(default=0)
    outcome: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
