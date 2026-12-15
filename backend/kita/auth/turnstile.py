"""Cloudflare Turnstile check, used by sign-up and by sign-in after repeated failures."""

import httpx
from fastapi import HTTPException

from kita.config import get_settings


def verify_turnstile(token: str | None, ip: str | None) -> None:
    """Raises 400 unless the token passes. A no-op when KITA_TURNSTILE_SECRET is unset."""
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
