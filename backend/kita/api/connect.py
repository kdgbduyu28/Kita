"""Connecting live channels, sync health, the internal tick, and seller sign-up."""

import hmac
import re
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

import httpx
from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select, text

from kita.auth.deps import CurrentUser, SellerDB
from kita.auth.passwords import hash_password
from kita.auth.routes import _set_cookies
from kita.auth.sessions import SESSION_TTL, create_session
from kita.config import get_settings
from kita.crypto import CredentialsUnavailable, encrypt
from kita.db import system_session
from kita.models import Channel, Seller, SyncRun, User
from kita.worker import drain, enqueue_due_syncs, enqueue_sync

router = APIRouter(tags=["connectors"])
DEFAULT_CHANNELS = [("shopee", "Shopee"), ("lazada", "Lazada"), ("tiktok", "TikTok Shop")]


class ConnectIn(BaseModel):
    kind: Literal["paymongo", "xendit", "shopify"]
    display_name: str = Field(min_length=1, max_length=120)
    secret_key: str | None = Field(default=None, max_length=200)
    shop: str | None = Field(default=None, max_length=200)
    token: str | None = Field(default=None, max_length=200)


class ChannelHealth(BaseModel):
    id: UUID
    kind: str
    display_name: str
    connected: bool
    last_synced_at: datetime | None
    last_error: str | None
    runs: list[dict[str, object]]


@router.post("/channels/connect")
def connect(db: SellerDB, user: CurrentUser, body: ConnectIn) -> ChannelHealth:
    if user.is_demo:
        raise HTTPException(403, "the demo can't connect live accounts; sign up to try this")
    if body.kind in ("paymongo", "xendit"):
        if not body.secret_key or not re.match(r"^(sk|xnd)_", body.secret_key):
            raise HTTPException(422, "paste the secret key (it starts with sk_ or xnd_)")
        creds = {"secret_key": body.secret_key}
    else:
        if not body.shop or not body.token:
            raise HTTPException(422, "enter the store domain and the Admin API access token")
        creds = {"shop": body.shop.strip().lower(), "token": body.token}
    try:
        secret = encrypt(creds)
    except CredentialsUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    channel = Channel(seller_id=user.seller_id, kind=body.kind, display_name=body.display_name,
                      credentials=secret)
    db.add(channel)
    db.flush()
    enqueue_sync(user.seller_id, channel.id)
    return _health(db, channel)


def _health(db: SellerDB, c: Channel) -> ChannelHealth:
    runs = db.scalars(select(SyncRun).where(SyncRun.channel_id == c.id)
                      .order_by(SyncRun.started_at.desc()).limit(10)).all()
    return ChannelHealth(
        id=c.id, kind=c.kind, display_name=c.display_name, connected=c.credentials is not None,
        last_synced_at=c.last_synced_at, last_error=c.last_error,
        runs=[{"started_at": r.started_at, "status": r.status, "pages": r.pages,
               "fetched": r.fetched, "created": r.created, "duplicates": r.duplicates,
               "retries": r.retries, "error": r.error} for r in runs],
    )


@router.get("/channels/health")
def health(db: SellerDB) -> list[ChannelHealth]:
    return [_health(db, c) for c in db.scalars(select(Channel).order_by(Channel.created_at))]


@router.post("/channels/{channel_id}/sync", status_code=202)
def sync_now(db: SellerDB, user: CurrentUser, channel_id: UUID) -> dict[str, bool]:
    c = db.get(Channel, channel_id)
    if c is None:
        raise HTTPException(404, "channel not found")
    if not c.credentials:
        raise HTTPException(422, "this channel imports reports; it has no live connection")
    return {"queued": enqueue_sync(user.seller_id, c.id)}


@router.post("/internal/tick")
def tick(x_kita_internal: Annotated[str | None, Header()] = None) -> dict[str, int]:
    secret = get_settings().internal_secret
    if not secret or not x_kita_internal or not hmac.compare_digest(secret, x_kita_internal):
        raise HTTPException(404, "not found")
    queued = enqueue_due_syncs()
    return {"queued": queued, "ran": drain(max_jobs=10)}


class SignupIn(BaseModel):
    shop_name: str = Field(min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(min_length=10, max_length=200)
    turnstile_token: str | None = None


def _verify_turnstile(token: str | None, ip: str | None) -> None:
    secret = get_settings().turnstile_secret
    if not secret:
        return
    if not token:
        raise HTTPException(400, "please complete the human check")
    try:
        r = httpx.post("https://challenges.cloudflare.com/turnstile/v0/siteverify",
                       data={"secret": secret, "response": token, "remoteip": ip or ""}, timeout=5)
        ok = r.json().get("success") is True
    except (httpx.HTTPError, ValueError):
        ok = False
    if not ok:
        raise HTTPException(400, "the human check failed; try again")


@router.post("/auth/signup", status_code=204)
def signup(body: SignupIn, request: Request, response: Response) -> None:
    _verify_turnstile(body.turnstile_token, request.client.host if request.client else None)
    base = re.sub(r"[^a-z0-9]+", "-", body.shop_name.lower()).strip("-")[:60] or "shop"
    with system_session() as db:
        if db.scalar(select(User).where(func.lower(User.email) == body.email.lower())):
            raise HTTPException(409, "an account with this email already exists")
        n = db.scalar(select(func.count()).select_from(Seller).where(Seller.slug.like(f"{base}%")))
        seller = Seller(slug=f"{base}-{n + 1}" if n else base, name=body.shop_name.strip())
        db.add(seller)
        db.flush()
        user = User(seller_id=seller.id, email=body.email.lower(),
                    password_hash=hash_password(body.password))
        db.add(user)
        db.flush()
        from kita.db import enter_seller_scope

        enter_seller_scope(db, seller.id)
        for kind, name in DEFAULT_CHANNELS:
            db.add(Channel(seller_id=seller.id, kind=kind, display_name=name))
        db.flush()
        db.execute(text("RESET ROLE"))  # sessions table isn't readable by kita_app
        raw, csrf = create_session(db, user.id, SESSION_TTL)
    _set_cookies(response, raw, csrf, int(SESSION_TTL.total_seconds()))
