"""Push new exceptions to an automation tool (e.g. n8n) through a signed webhook."""

import hashlib
import hmac
import json
import logging
from typing import Any

import httpx

from kita.config import get_settings

log = logging.getLogger(__name__)


def sign(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def send_exceptions(events: list[dict[str, Any]]) -> bool:
    """POST {"event": "exceptions.created", "items": [...]}. Never raises."""
    s = get_settings()
    if not s.webhook_url or not events:
        return False
    body = json.dumps({"event": "exceptions.created", "items": events}, default=str).encode()
    try:
        r = httpx.post(
            s.webhook_url, content=body, timeout=3,
            headers={"Content-Type": "application/json",
                     "X-Kita-Signature": sign(body, s.webhook_secret)},
        )
        r.raise_for_status()
        return True
    except httpx.HTTPError:
        log.warning("webhook delivery failed", exc_info=True)
        return False
