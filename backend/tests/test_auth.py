from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text, update

from kita.auth.passwords import hash_password
from kita.db import system_session
from kita.models import AuthSession, User


def _user(seller_id: UUID, email: str = "ana@example.com", pw: str = "s3cret-pass") -> None:
    with system_session() as db:
        db.add(User(seller_id=seller_id, email=email, password_hash=hash_password(pw)))


def _login(client: TestClient) -> None:
    r = client.post("/api/v1/auth/login", json={"email": "ana@example.com", "password": "s3cret-pass"})
    assert r.status_code == 204


def test_login_round_trip(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("Ana Shop")
    _user(sid)
    _login(client)
    assert "kita_session" in client.cookies and "kita_csrf" in client.cookies
    me = client.get("/api/v1/auth/me").json()
    assert me["seller"]["id"] == str(sid)
    assert me["is_demo"] is False


def test_bad_credentials_same_answer(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    _user(make_seller("A"))
    wrong_pw = client.post("/api/v1/auth/login", json={"email": "ana@example.com", "password": "x"})
    unknown = client.post("/api/v1/auth/login", json={"email": "who@example.com", "password": "x"})
    assert wrong_pw.status_code == unknown.status_code == 401
    assert wrong_pw.json() == unknown.json()


def test_expired_session_is_401(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    _user(make_seller("A"))
    _login(client)
    with system_session() as db:
        db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(minutes=1)))
    assert client.get("/api/v1/auth/me").status_code == 401


def test_logout_needs_csrf(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    _user(make_seller("A"))
    _login(client)
    assert client.post("/api/v1/auth/logout").status_code == 403
    csrf = client.cookies["kita_csrf"]
    assert client.post("/api/v1/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401


def test_demo_before_seeding_is_503(client: TestClient) -> None:
    assert client.post("/api/v1/auth/demo").status_code == 503


def test_no_cookie_is_401(client: TestClient) -> None:
    assert client.get("/api/v1/auth/me").status_code == 401


def _attempt(client: TestClient, email: str, pw: str, ip: str = "203.0.113.5",
             token: str | None = None) -> int:
    body: dict[str, str] = {"email": email, "password": pw}
    if token:
        body["turnstile_token"] = token
    r = client.post("/api/v1/auth/login", json=body, headers={"cf-connecting-ip": ip})
    return r.status_code


def test_login_locks_after_five_failures_per_email(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    _user(make_seller("A"))
    # Different IPs each time: the per-email counter alone must stop it.
    assert [_attempt(client, "ana@example.com", "x", f"198.51.100.{i}") for i in range(5)] == [401] * 5
    locked = client.post("/api/v1/auth/login",
                         json={"email": "ANA@example.com", "password": "s3cret-pass"},
                         headers={"cf-connecting-ip": "198.51.100.99"})
    assert locked.status_code == 429
    assert locked.headers["retry-after"] == "900"


def test_login_locks_after_five_failures_per_ip(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    _user(make_seller("A"))
    assert [_attempt(client, f"who{i}@example.com", "x") for i in range(5)] == [401] * 5
    assert _attempt(client, "ana@example.com", "s3cret-pass") == 429
    # Another address is unaffected.
    assert _attempt(client, "ana@example.com", "s3cret-pass", ip="192.0.2.1") == 204


def test_success_resets_the_email_counter(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    _user(make_seller("A"))
    for i in range(2):
        assert _attempt(client, "ana@example.com", "x", f"198.51.100.{i}") == 401
    assert _attempt(client, "ana@example.com", "s3cret-pass", "198.51.100.50") == 204
    # Five fresh failures are allowed again before the lock.
    assert [_attempt(client, "ana@example.com", "x", f"198.51.100.{10 + i}")
            for i in range(5)] == [401] * 5
    assert _attempt(client, "ana@example.com", "s3cret-pass", "198.51.100.60") == 429


def test_human_check_required_after_three_failures(
    client: TestClient, make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    from kita.auth import turnstile
    from kita.config import get_settings

    monkeypatch.setattr(get_settings(), "turnstile_secret", "test-secret")
    seen: list[str] = []

    class _Resp:
        def __init__(self, ok: bool) -> None:
            self.ok = ok

        def json(self) -> dict[str, bool]:
            return {"success": self.ok}

    def fake_post(url: str, data: dict[str, str], timeout: int) -> _Resp:
        seen.append(data["response"])
        return _Resp(data["response"] == "good")

    monkeypatch.setattr(turnstile.httpx, "post", fake_post)
    _user(make_seller("A"))
    assert [_attempt(client, "ana@example.com", "x") for _ in range(3)] == [401] * 3
    assert seen == []  # no check before the third failure
    assert _attempt(client, "ana@example.com", "s3cret-pass") == 400  # no token
    assert _attempt(client, "ana@example.com", "s3cret-pass", token="bad") == 400
    assert _attempt(client, "ana@example.com", "s3cret-pass", token="good") == 204
    assert seen == ["bad", "good"]


def test_rate_limit_keys_are_not_stored_raw(
    client: TestClient, make_seller: Callable[[str], UUID]
) -> None:
    _user(make_seller("A"))
    _attempt(client, "ana@example.com", "x")
    with system_session() as db:
        rows = db.execute(text("SELECT bucket, key_hash FROM kita.rate_limit_hits")).all()
    assert {r.bucket for r in rows} == {"login_email", "login_ip"}
    assert all(b"ana@" not in bytes(r.key_hash) and len(r.key_hash) == 32 for r in rows)
