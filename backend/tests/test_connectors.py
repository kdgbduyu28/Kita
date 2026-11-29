"""Connectors against recorded responses shaped from each provider's docs."""

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import httpx
import pytest
import respx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from kita.config import get_settings
from kita.connectors.base import RetryableError, with_retries
from kita.connectors.paymongo import PayMongoConnector
from kita.connectors.shopify import ShopifyConnector
from kita.connectors.sync import sync_channel
from kita.connectors.xendit import XenditConnector
from kita.db import seller_session
from kita.models import Channel, MoneyEvent, Order, Payout, SyncRun
from kita.worker import claim, drain, enqueue_sync, finish

T0 = int(datetime(2026, 11, 20, 4, 0, tzinfo=UTC).timestamp())


def pm_payment(i: int, status: str = "paid") -> dict[str, object]:
    return {"id": f"pay_{i}", "type": "payment", "attributes": {
        "amount": 150_000, "fee": 5_250 + 1_500, "net_amount": 143_250, "status": status,
        "paid_at": T0 + i, "created_at": T0 + i, "external_reference_number": f"WEB-{i}",
        "source": {"type": "card" if i % 2 else "gcash"}}}


@respx.mock
def test_paymongo_pages_then_payouts_and_is_idempotent(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    pages = iter([
        {"data": [pm_payment(1), pm_payment(2)], "has_more": True},
        {"data": [pm_payment(3), pm_payment(4, status="failed")], "has_more": False},
    ])
    respx.get("https://api.paymongo.com/v1/payments").mock(side_effect=lambda req: httpx.Response(200, json=next(pages, {"data": [], "has_more": False})))
    respx.get("https://api.paymongo.com/v1/payouts").mock(return_value=httpx.Response(200, json={
        "data": [{"id": "po_1", "attributes": {"amount": 420_000, "net_amount": 420_000,
                                               "paid_at": T0 + 200000, "created_at": T0 + 200000,
                                               "reference_number": "PMREF1"}}],
        "has_more": False}))
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="paymongo", display_name="PayMongo")
        db.add(ch)
        db.flush()
        run = sync_channel(db, ch, PayMongoConnector("sk_test_x"), sleep=lambda s: None)
        assert run.status == "ok" and run.pages == 3
        assert db.scalar(select(func.count()).select_from(Order)) == 3
        assert db.scalar(select(func.count()).select_from(MoneyEvent)) == 6
        assert db.scalar(select(func.count()).select_from(Payout)) == 1
        fee = db.scalar(select(MoneyEvent.amount_centavos).where(MoneyEvent.type == "transaction_fee").limit(1))
        assert fee == -6_750
        # Re-sync from the start: nothing new.
        ch.sync_cursor = {}
        pages = iter([{"data": [pm_payment(1), pm_payment(2), pm_payment(3)], "has_more": False}])
        again = sync_channel(db, ch, PayMongoConnector("sk_test_x"), sleep=lambda s: None)
        assert again.created == 0 and again.duplicates > 0


@respx.mock
def test_rate_limit_is_retried_with_retry_after() -> None:
    calls = iter([httpx.Response(429, headers={"retry-after": "2"}),
                  httpx.Response(200, json={"data": [], "has_more": False})])
    respx.get("https://api.xendit.co/transactions").mock(side_effect=lambda req: next(calls))
    waits: list[float] = []
    page, retries = with_retries(lambda: XenditConnector("xnd_x").fetch({}), sleep=waits.append)
    assert retries == 1 and waits == [2.0] and page.items == []


def test_retries_give_up() -> None:
    def boom() -> None:
        raise RetryableError("HTTP 503")

    with pytest.raises(RetryableError):
        with_retries(boom, attempts=3, sleep=lambda s: None)


@respx.mock
def test_bad_credentials_fail_the_run(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    respx.get("https://api.xendit.co/transactions").mock(return_value=httpx.Response(401))
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="xendit", display_name="Xendit")
        db.add(ch)
        db.flush()
        run = sync_channel(db, ch, XenditConnector("xnd_bad"), sleep=lambda s: None)
        assert run.status == "failed" and "credentials" in (run.error or "")
        assert ch.last_error


def test_xendit_normalize_pesos_to_centavos() -> None:
    batch = XenditConnector("xnd_x").normalize([{
        "id": "txn_1", "reference_id": "WEB-9", "amount": 1499.5, "created": "2026-11-20T04:00:00Z",
        "channel_category": "EWALLET", "fee": {"xendit_fee": 29.99, "value_added_tax": 3.6}}])
    assert batch.orders[0].gross_centavos == 149_950
    assert [e.amount_centavos for e in batch.events] == [149_950, -3_359]


@respx.mock
def test_shopify_cursor_and_lines() -> None:
    node = {"id": "gid://shopify/Order/1", "name": "#1001", "createdAt": "2026-11-20T04:00:00Z",
            "updatedAt": "2026-11-21T00:00:00Z", "displayFinancialStatus": "PAID", "cancelledAt": None,
            "totalPriceSet": {"shopMoney": {"amount": "1299.00", "currencyCode": "PHP"}},
            "lineItems": {"nodes": [{"sku": "LB-TOT-CV-001", "title": "Canvas Tote", "quantity": 1,
                                     "originalUnitPriceSet": {"shopMoney": {"amount": "1299.00"}}}]}}
    respx.post("https://lakbay-test.myshopify.com/admin/api/2025-10/graphql.json").mock(
        return_value=httpx.Response(200, json={"data": {"orders": {
            "pageInfo": {"hasNextPage": False, "endCursor": None}, "nodes": [node]}}}))
    c = ShopifyConnector("lakbay-test.myshopify.com", "shpat_x")
    page = c.fetch({})
    assert page.next_cursor == {"after": None, "updated_since": "2026-11-21T00:00:00Z"}
    order = c.normalize(page.items).orders[0]
    assert order.external_id == "1001" and order.lines == [("LB-TOT-CV-001", "Canvas Tote", 1, 129_900)]


def test_queue_dedupes_and_backs_off(make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="xendit", display_name="Xendit")
        db.add(ch)
        db.flush()
        cid = ch.id
    assert enqueue_sync(sid, cid) is True
    assert enqueue_sync(sid, cid) is False  # already queued
    job = claim()
    assert job is not None and job["attempts"] == 1
    finish(job["id"], False, "boom", job["attempts"])
    assert claim() is None  # backed off into the future
    # A channel without credentials is a no-op job that succeeds.
    assert drain() == 0


def test_connect_requires_key_and_hides_it(client: TestClient, make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.factories import add_user

    monkeypatch.setattr(get_settings(), "fernet_key", Fernet.generate_key().decode())
    sid = make_seller("A")
    add_user(sid, "a@example.com")
    client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "pass-1234"})
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    assert client.post("/api/v1/channels/connect", json={"kind": "xendit", "display_name": "X", "secret_key": "nope"}, headers=h).status_code == 422
    r = client.post("/api/v1/channels/connect", json={"kind": "xendit", "display_name": "Xendit", "secret_key": "xnd_development_abc"}, headers=h)
    assert r.status_code == 200 and "xnd_development_abc" not in r.text
    with seller_session(sid) as db:
        stored = db.scalar(select(Channel.credentials).where(Channel.kind == "xendit"))
        assert stored and "xnd_development_abc" not in stored
        assert db.scalar(select(func.count()).select_from(SyncRun)) == 0


def test_signup_and_tick(client: TestClient, db_url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    r = client.post("/api/v1/auth/signup", json={"shop_name": "Ana's Bags", "email": "ana@example.com", "password": "long-enough-pw"})
    assert r.status_code == 204
    me = client.get("/api/v1/auth/me").json()
    assert me["seller"]["name"] == "Ana's Bags"
    assert {c["kind"] for c in client.get("/api/v1/channels").json()} == {"shopee", "lazada", "tiktok"}
    dup = client.post("/api/v1/auth/signup", json={"shop_name": "X Shop", "email": "ANA@example.com", "password": "long-enough-pw"})
    assert dup.status_code == 409
    assert client.post("/api/v1/internal/tick").status_code == 404
    monkeypatch.setattr(get_settings(), "internal_secret", "s3cret")
    assert client.post("/api/v1/internal/tick", headers={"X-Kita-Internal": "wrong"}).status_code == 404
    assert client.post("/api/v1/internal/tick", headers={"X-Kita-Internal": "s3cret"}).json() == {"queued": 0, "ran": 0}
