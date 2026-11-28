import hashlib
import hmac

import httpx
import pytest

from kita.config import get_settings
from kita.integrations import webhook


def test_signature_matches_hmac() -> None:
    body = b'{"a":1}'
    assert webhook.sign(body, "s3") == "sha256=" + hmac.new(b"s3", body, hashlib.sha256).hexdigest()


def test_disabled_without_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "webhook_url", "")
    assert webhook.send_exceptions([{"id": "x"}]) is False


def test_errors_are_swallowed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "webhook_url", "http://127.0.0.1:9/nope")

    def boom(*a: object, **k: object) -> None:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "post", boom)
    assert webhook.send_exceptions([{"id": "x"}]) is False
