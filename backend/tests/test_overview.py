from collections.abc import Callable
from uuid import UUID

from fastapi.testclient import TestClient

from tests.factories import build_shop


def _login(client: TestClient, email: str) -> None:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": "pass-1234"})
    assert r.status_code == 204


def test_november_buckets(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    o = client.get("/api/v1/overview", params={"month": "2026-11"}).json()
    assert o["gross_sales"] == 200_000
    assert o["seller_vouchers"] == -5_000
    assert o["commission"] == -4_000
    assert o["fees"] == -1_120
    assert o["shipping"] == -9_500
    assert o["withholding"] == -475
    parts = ("gross_sales", "seller_vouchers", "commission", "fees", "shipping", "refunds", "withholding", "other")
    assert o["net"] == sum(o[k] for k in parts) == 179_905
    assert o["received"] == 50_000 - 4_000 - 1_120 + 100_000 - 5_000 - 475
    assert [c["amount"] for c in o["owed_by_channel"]] == [40_500]
    assert o["latest_month_with_data"] == "2026-11"


def test_nov_30_event_is_not_in_december(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    dec = client.get("/api/v1/overview", params={"month": "2026-12"}).json()
    assert dec["gross_sales"] == 0


def test_empty_month_is_all_zeros(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    o = client.get("/api/v1/overview", params={"month": "2025-01"}).json()
    assert o["net"] == 0 and o["received"] == 0 and o["owed_by_channel"] == []


def test_bad_month_is_422(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    assert client.get("/api/v1/overview", params={"month": "2026-13"}).status_code == 422


def test_other_seller_sees_nothing(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    build_shop(make_seller("B"), "b@example.com")
    _login(client, "b@example.com")
    o = client.get("/api/v1/overview", params={"month": "2026-11"}).json()
    assert o["gross_sales"] == 200_000  # only B's own three orders, not A's six


def test_needs_sign_in(client: TestClient) -> None:
    assert client.get("/api/v1/overview").status_code == 401
