"""Connecting a TikTok Shop with the seller's own custom app. Hidden until it is configured."""

from datetime import datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, HTTPException, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from kita.auth.deps import CurrentUser, SellerDB
from kita.config import get_settings
from kita.connectors.base import ConnectorError, RetryableError
from kita.connectors.settlements import lock_channel
from kita.connectors.tiktok_auth import (
    STATE_TTL,
    AuthorizationFailed,
    authorize_url,
    available,
    check_state,
    exchange_code,
    new_state,
)
from kita.crypto import CredentialsUnavailable, encrypt
from kita.db import seller_session
from kita.models import Channel
from kita.models.enums import RECONNECT
from kita.worker import enqueue_sync

router = APIRouter(prefix="/tiktok", tags=["tiktok"])
STATE_COOKIE = "kita_tiktok_state"
COOKIE_PATH = "/api/v1/tiktok"


class TikTokStatus(BaseModel):
    available: bool
    connected: bool
    needs_reconnect: bool
    channel_id: UUID | None
    last_synced_at: datetime | None
    last_error: str | None


def _channel(db: Session) -> Channel | None:
    """The shop's TikTok channel: the one report uploads already use, so both share a ledger."""
    return db.scalars(
        select(Channel).where(Channel.kind == "tiktok")
        .order_by(Channel.credentials.is_(None), Channel.created_at, Channel.id).limit(1)).first()


def _status(db: Session, is_demo: bool) -> TikTokStatus:
    c = _channel(db)
    connected = c is not None and c.credentials is not None
    return TikTokStatus(
        available=available() and not is_demo, connected=connected,
        needs_reconnect=bool(c and connected and c.status == RECONNECT),
        channel_id=c.id if c else None, last_synced_at=c.last_synced_at if c else None,
        last_error=c.last_error if c and connected else None)


@router.get("/status")
def status(db: SellerDB, user: CurrentUser) -> TikTokStatus:
    return _status(db, user.is_demo)


@router.get("/connect")
def connect(user: CurrentUser, response: Response) -> dict[str, str]:
    if user.is_demo:
        raise HTTPException(403, "the demo can't connect TikTok Shop; sign up to try this")
    if not available():
        raise HTTPException(503, "TikTok Shop isn't set up on this server yet")
    state, nonce = new_state(user.seller_id)
    response.set_cookie(STATE_COOKIE, nonce, max_age=STATE_TTL, httponly=True,
                        secure=get_settings().cookie_secure, samesite="lax", path=COOKIE_PATH)
    return {"url": authorize_url(state)}


def _finish(result: str) -> RedirectResponse:
    r = RedirectResponse(f"/channels?tiktok={result}", status_code=303)
    r.delete_cookie(STATE_COOKIE, path=COOKIE_PATH)
    return r


@router.get("/callback")
def callback(
    user: CurrentUser, code: str = "", state: str = "", error: str | None = None,
    nonce: Annotated[str | None, Cookie(alias=STATE_COOKIE)] = None,
) -> RedirectResponse:
    if user.is_demo or not available() or not check_state(state, user.seller_id, nonce):
        return _finish("failed")
    if error or not code or code == "null":
        return _finish("cancelled")
    try:
        creds = exchange_code(code)
        secret = encrypt(creds)
    except AuthorizationFailed as exc:
        return _finish(exc.reason)
    except (ConnectorError, RetryableError, CredentialsUnavailable):
        return _finish("failed")
    with seller_session(user.seller_id) as db:
        found = _channel(db)
        channel = lock_channel(db, found.id) if found else None
        if channel is None:
            channel = Channel(seller_id=user.seller_id, kind="tiktok", display_name="TikTok Shop",
                              sync_cursor={})
            db.add(channel)
        cursor = dict(channel.sync_cursor or {})
        if cursor.get("shop_id", creds["shop_id"]) != creds["shop_id"]:
            return _finish("othershop")  # two shops' orders must not share one channel
        channel.sync_cursor = {**cursor, "shop_id": creds["shop_id"]}
        channel.credentials, channel.status, channel.last_error = secret, "active", None
        db.flush()
        channel_id = channel.id
    enqueue_sync(user.seller_id, channel_id)  # after the commit, so the worker sees the channel
    return _finish("connected")


@router.post("/disconnect")
def disconnect(db: SellerDB, user: CurrentUser) -> TikTokStatus:
    """Forget the tokens. The ledger and the sync position stay."""
    found = _channel(db)
    channel = lock_channel(db, found.id) if found else None
    if channel is None or not channel.credentials:
        raise HTTPException(404, "TikTok Shop isn't connected")
    channel.credentials, channel.status, channel.last_error = None, "active", None
    db.flush()
    return _status(db, user.is_demo)
