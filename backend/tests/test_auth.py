from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import update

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
