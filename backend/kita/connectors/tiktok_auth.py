"""TikTok Shop authorization: the link, the OAuth state, and tokens that renew themselves.

Docs: https://partner.tiktokshop.com/docv2/page/authorization-overview-202407 — access tokens
last 7 days by default; renewing one also returns a refresh token, which is always the one kept.
"""

import hashlib
import hmac
import secrets
import time
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx

from kita.config import get_settings
from kita.connectors.base import ConnectorError, RetryableError
from kita.connectors.settlements import lock_channel
from kita.connectors.tiktok import (
    CURRENCY,
    SHOPS,
    ReconnectNeeded,
    RequestRejected,
    TokenRejected,
    call,
    send,
)
from kita.crypto import CredentialsUnavailable, decrypt, encrypt
from kita.db import seller_session

AUTHORIZE = "https://services.tiktokshop.com/open/authorize"
TOKEN = "https://auth.tiktok-shops.com/api/v2/token"
SCOPE = "seller.finance.info"
REGION = "PH"
SELLER = 0  # user_type of a normal seller authorization
STATE_TTL = 30 * 60  # as long as TikTok's authorization code lasts
RENEW_EARLY = 24 * 3600  # renew an access token in its last day


class AuthorizationFailed(ConnectorError):
    """`reason` is a short word the web app turns into a message."""

    def __init__(self, reason: str):
        super().__init__(f"TikTok Shop authorization failed: {reason}")
        self.reason = reason


def available() -> bool:
    """Everything a connection needs is set on this server; until then it stays hidden."""
    s = get_settings()
    return bool(s.tiktok_app_key and s.tiktok_app_secret and s.tiktok_service_id and s.fernet_key)


def _mac(seller_id: UUID, nonce: str, expires: str) -> str:
    message = f"tiktok-state.{seller_id}.{nonce}.{expires}"
    return hmac.new(get_settings().secret_key.encode(), message.encode(),
                    hashlib.sha256).hexdigest()


def new_state(seller_id: UUID, now: float | None = None) -> tuple[str, str]:
    """(state, nonce). The nonce goes in a cookie that the callback deletes, so a state works
    once, in the browser that asked for it, for the seller who asked."""
    nonce = secrets.token_urlsafe(24)
    expires = str(int(now if now is not None else time.time()) + STATE_TTL)
    return f"{nonce}.{expires}.{_mac(seller_id, nonce, expires)}", nonce


def check_state(state: str, seller_id: UUID, nonce: str | None, now: float | None = None) -> bool:
    try:
        got, expires, mac = state.split(".")
        fresh = int(expires) > (now if now is not None else time.time())
    except ValueError:
        return False
    return (fresh and bool(nonce)
            and hmac.compare_digest(got.encode(), (nonce or "").encode())
            and hmac.compare_digest(mac.encode(), _mac(seller_id, got, expires).encode()))


def authorize_url(state: str) -> str:
    return AUTHORIZE + "?" + urlencode(
        {"service_id": get_settings().tiktok_service_id, "state": state})


def _token(client: httpx.Client, step: str, params: dict[str, str]) -> dict[str, Any]:
    s = get_settings()
    data = send(client, f"{TOKEN}/{step}", {
        "app_key": s.tiktok_app_key, "app_secret": s.tiktok_app_secret, **params})
    try:
        return {**data, "tokens": {
            "access_token": str(data["access_token"]),
            "refresh_token": str(data["refresh_token"]),
            "access_expires_at": int(data["access_token_expire_in"]),
            "refresh_expires_at": int(data["refresh_token_expire_in"]),
        }}
    except (KeyError, TypeError, ValueError):
        raise ConnectorError("TikTok Shop's token answer wasn't in the expected form") from None


def exchange_code(code: str, client: httpx.Client | None = None) -> dict[str, Any]:
    """Trade the callback's code for credentials to store. One Philippine shop only."""
    c = client or httpx.Client(timeout=20)
    # "authorized_code" is TikTok's own spelling, not OAuth's "authorization_code".
    data = _token(c, "get", {"auth_code": code, "grant_type": "authorized_code"})
    if data.get("user_type") != SELLER:
        raise AuthorizationFailed("account")
    scopes = data.get("granted_scopes")
    if isinstance(scopes, list) and SCOPE not in scopes:
        raise AuthorizationFailed("scope")
    tokens = data["tokens"]
    s = get_settings()
    found = call(c, s.tiktok_app_key, s.tiktok_app_secret, tokens["access_token"], SHOPS)
    shops = [x for x in found.get("shops") or [] if x.get("region") == REGION]
    if len(shops) != 1 or not shops[0].get("id") or not shops[0].get("cipher"):
        raise AuthorizationFailed("shop")
    return {**tokens, "shop_id": str(shops[0]["id"]), "shop_cipher": str(shops[0]["cipher"]),
            "currency": CURRENCY}


def fresh_credentials(
    seller_id: UUID, channel_id: UUID, *, rejected: str | None = None,
    client: httpx.Client | None = None, now: float | None = None,
) -> dict[str, Any] | None:
    """The channel's credentials with a usable access token, renewed first if needed.

    Runs in its own transaction holding the channel's lock: a second sync waits, then reads the
    tokens the first one saved instead of spending the same refresh token again. The new pair is
    committed before anything uses it, so a sync that fails later can't lose it. `rejected` is an
    access token TikTok just refused; it is renewed whatever its expiry says.
    """
    now = now if now is not None else time.time()
    with seller_session(seller_id) as db:
        channel = lock_channel(db, channel_id)
        if channel is None or not channel.credentials:
            return None
        if not available():
            raise ConnectorError("TikTok Shop isn't configured on this server")
        try:
            creds = decrypt(channel.credentials)
        except CredentialsUnavailable:
            raise ReconnectNeeded(
                "Reconnect needed: the saved TikTok Shop connection can't be read") from None
        usable = creds["access_token"] != rejected and creds["access_expires_at"] > now
        if usable and creds["access_expires_at"] > now + RENEW_EARLY:
            return creds
        if creds["refresh_expires_at"] <= now:
            if usable:
                return creds
            raise ReconnectNeeded("Reconnect needed: the TikTok Shop authorization has expired")
        try:
            data = _token(client or httpx.Client(timeout=20), "refresh", {
                "refresh_token": creds["refresh_token"], "grant_type": "refresh_token"})
        except RetryableError:
            if usable:
                return creds  # still good for now; the next sync tries again
            raise
        except (RequestRejected, TokenRejected) as exc:
            # UNVERIFIED: the docs give no codes for a dead refresh token, so any refusal that
            # isn't temporary counts as one.
            raise ReconnectNeeded(
                f"Reconnect needed: TikTok Shop ended this authorization. {exc}") from None
        creds.update(data["tokens"])
        channel.credentials = encrypt(creds)
        return creds
