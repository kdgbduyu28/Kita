"""Server-side sessions. The cookie holds a random token; the database holds only its hash."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from kita.models import AuthSession, User

SESSION_COOKIE = "kita_session"
CSRF_COOKIE = "kita_csrf"
CSRF_HEADER = "X-CSRF-Token"
SESSION_TTL = timedelta(days=14)
DEMO_SESSION_TTL = timedelta(days=1)


def _hash(raw_token: str) -> bytes:
    return hashlib.sha256(raw_token.encode()).digest()


def create_session(db: Session, user_id: UUID, ttl: timedelta) -> tuple[str, str]:
    """Store a new session and return (raw_token, csrf_token)."""
    raw = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    db.add(
        AuthSession(
            token_hash=_hash(raw),
            user_id=user_id,
            csrf_token=csrf,
            expires_at=datetime.now(UTC) + ttl,
        )
    )
    db.flush()
    return raw, csrf


def resolve_session(db: Session, raw_token: str) -> tuple[User, AuthSession] | None:
    row = db.execute(
        select(User, AuthSession)
        .join(AuthSession, AuthSession.user_id == User.id)
        .where(AuthSession.token_hash == _hash(raw_token))
        .where(AuthSession.expires_at > datetime.now(UTC))
    ).first()
    return (row[0], row[1]) if row else None


def delete_session(db: Session, raw_token: str) -> None:
    db.execute(delete(AuthSession).where(AuthSession.token_hash == _hash(raw_token)))
