from datetime import datetime
from typing import Any
from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import Computed, ForeignKey, LargeBinary, String, func
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from kita.models.base import Base, Timestamps, UUIDPk

EMBED_DIM = 384


class RagDocument(UUIDPk, Base):
    __tablename__ = "rag_documents"

    slug: Mapped[str] = mapped_column(String(120), unique=True)
    title: Mapped[str] = mapped_column(String(300))
    source_url: Mapped[str | None]
    content_hash: Mapped[str] = mapped_column(String(64))
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class RagChunk(UUIDPk, Base):
    __tablename__ = "rag_chunks"

    document_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.rag_documents.id", ondelete="CASCADE")
    )
    position: Mapped[int]
    heading: Mapped[str] = mapped_column(default="")
    text: Mapped[str]
    tsv: Mapped[Any] = mapped_column(TSVECTOR, Computed(
            "setweight(to_tsvector('english', heading), 'A') || to_tsvector('english', text)",
            persisted=True,
        ))
    embedding: Mapped[list[float] | None] = mapped_column(Vector(EMBED_DIM))


class CopilotMessage(UUIDPk, Timestamps, Base):
    __tablename__ = "copilot_messages"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    user_id: Mapped[UUID] = mapped_column(ForeignKey("kita.users.id", ondelete="CASCADE"))
    question: Mapped[str]
    answer: Mapped[dict[str, Any]] = mapped_column(JSONB)
    route: Mapped[str | None] = mapped_column(String(80))
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    feedback: Mapped[str | None] = mapped_column(String(4))
    feedback_note: Mapped[str | None]


class EvalCandidate(UUIDPk, Timestamps, Base):
    __tablename__ = "eval_candidates"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(20))
    ref_id: Mapped[UUID | None]
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(10), default="new")


class MCPToken(Timestamps, Base):
    __tablename__ = "mcp_tokens"

    token_hash: Mapped[bytes] = mapped_column(LargeBinary, primary_key=True)
    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    label: Mapped[str] = mapped_column(String(80), default="MCP client")
    revoked: Mapped[bool] = mapped_column(default=False)


class CopilotProposal(UUIDPk, Timestamps, Base):
    __tablename__ = "copilot_proposals"

    seller_id: Mapped[UUID] = mapped_column(ForeignKey("kita.sellers.id", ondelete="CASCADE"))
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("kita.copilot_messages.id", ondelete="CASCADE")
    )
    kind: Mapped[str] = mapped_column(String(30))
    args: Mapped[dict[str, Any]] = mapped_column(JSONB)
    summary: Mapped[str]
    reason: Mapped[str | None]
    status: Mapped[str] = mapped_column(String(10), default="pending")
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("kita.users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]
