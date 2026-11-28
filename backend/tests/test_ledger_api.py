import uuid
from collections.abc import Callable
from uuid import UUID

from fastapi.testclient import TestClient

from tests.factories import build_shop


def _login(client: TestClient, email: str) -> None:
    assert client.post(
        "/api/v1/auth/login", json={"email": email, "password": "pass-1234"}
    ).status_code == 204


def test_pagination_returns_each_event_once(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    seen, cursor = [], None
    while True:
        params = {"limit": 3, **({"cursor": cursor} if cursor else {})}
        page = client.get("/api/v1/ledger/events", params=params).json()
        seen += [e["id"] for e in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert len(seen) == len(set(seen)) == 8
    full = client.get("/api/v1/ledger/events", params={"limit": 200}).json()["items"]
    assert [e["id"] for e in full] == seen
    days = [e["occurred_on"] for e in full]
    assert days == sorted(days, reverse=True)


def test_filters_combine(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    r = client.get(
        "/api/v1/ledger/events",
        params={"type": ["sale", "commission"], "date_from": "2026-11-05", "date_to": "2026-11-30"},
    ).json()
    assert sorted(e["type"] for e in r["items"]) == ["sale", "sale"]


def test_bad_cursor_is_400(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    assert client.get("/api/v1/ledger/events", params={"cursor": "garbage!!"}).status_code == 400


def test_other_sellers_order_is_plain_404(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    a = build_shop(make_seller("A"), "a@example.com")
    build_shop(make_seller("B"), "b@example.com")
    _login(client, "b@example.com")
    theirs = client.get(f"/api/v1/orders/{a.order_ids[0]}")
    missing = client.get(f"/api/v1/orders/{uuid.uuid4()}")
    assert theirs.status_code == missing.status_code == 404
    assert theirs.json() == missing.json()


def test_order_detail_events_sum_to_net(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    a = build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    d = client.get(f"/api/v1/orders/{a.order_ids[1]}").json()
    assert sum(e["amount"] for e in d["events"]) == 100_000 - 5_000 - 475
    assert d["lines"][0]["title"] == "Canvas Tote"
    assert len(d["payouts"]) == 1


def test_channels_list(client: TestClient, make_seller: Callable[[str], UUID]) -> None:
    build_shop(make_seller("A"), "a@example.com")
    _login(client, "a@example.com")
    assert [c["kind"] for c in client.get("/api/v1/channels").json()] == ["shopee"]
