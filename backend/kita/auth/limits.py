"""Counting failed attempts, and AI use, in kita.rate_limit_hits (migration 0012).

Keys are HMACs of the email, IP or link id under the app secret, so the table never holds a
raw address. Only system sessions (the table owner) touch it.
"""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, Request
from sqlalchemy import text
from sqlalchemy.orm import Session

from kita.config import get_settings
from kita.db import system_session

WINDOW = timedelta(minutes=15)
KEEP = timedelta(days=1)
AI_PER_DAY = 60


def client_ip(request: Request) -> str:
    """Cloudflare's client address when the request came through it, else the socket peer."""
    return request.headers.get("cf-connecting-ip") or (
        request.client.host if request.client else ""
    )


def _key(bucket: str, value: str) -> bytes:
    secret = get_settings().secret_key.encode()
    return hmac.new(secret, f"{bucket}:{value}".encode(), hashlib.sha256).digest()


def count(db: Session, bucket: str, value: str, window: timedelta = WINDOW) -> int:
    return int(db.execute(
        text("SELECT count(*) FROM kita.rate_limit_hits "
             "WHERE bucket = :b AND key_hash = :k AND hit_at > :since"),
        {"b": bucket, "k": _key(bucket, value), "since": datetime.now(UTC) - window},
    ).scalar_one())


def hit(db: Session, bucket: str, value: str) -> None:
    db.execute(text("INSERT INTO kita.rate_limit_hits (bucket, key_hash) VALUES (:b, :k)"),
               {"b": bucket, "k": _key(bucket, value)})
    # Keep the table small without a cron: old rows go whenever someone fails.
    db.execute(text("DELETE FROM kita.rate_limit_hits WHERE hit_at < :old"),
               {"old": datetime.now(UTC) - KEEP})


def clear(db: Session, bucket: str, value: str) -> None:
    db.execute(text("DELETE FROM kita.rate_limit_hits WHERE bucket = :b AND key_hash = :k"),
               {"b": bucket, "k": _key(bucket, value)})


def use_ai(user_id: UUID) -> None:
    """Count one press of an AI button (explain, match, read a 2307) and refuse too many a day."""
    with system_session() as db:
        if count(db, "ai_day", str(user_id), KEEP) >= AI_PER_DAY:
            raise HTTPException(429, "you've used the AI features a lot today; try again tomorrow")
        hit(db, "ai_day", str(user_id))


def too_many(message: str, headers: dict[str, str] | None = None) -> HTTPException:
    return HTTPException(429, message, headers={
        "Retry-After": str(int(WINDOW.total_seconds())), **(headers or {})})
