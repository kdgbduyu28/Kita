"""Push new exceptions and weekly summaries to an automation tool (e.g. n8n), signed."""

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
    return bool(events) and _post({"event": "exceptions.created", "items": events})


def send_weekly(shop: str, summary: dict[str, Any]) -> bool:
    """POST {"event": "summary.weekly", "shop": ..., "summary": {...}}. Never raises."""
    return _post({"event": "summary.weekly", "shop": shop, "summary": summary})


def _post(payload: dict[str, Any]) -> bool:
    s = get_settings()
    if not s.webhook_url:
        return False
    body = json.dumps(payload, default=str).encode()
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
