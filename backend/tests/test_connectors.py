"""Connectors against recorded responses shaped from each provider's docs."""

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import httpx
import pytest
import respx
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from kita.config import get_settings
from kita.connectors.base import ConnectorError, RetryableError, with_retries
from kita.connectors.paymongo import PayMongoConnector
from kita.connectors.shopify import ShopifyConnector
from kita.connectors.sync import sync_channel, upsert_batch
from kita.connectors.xendit import XenditConnector
from kita.db import seller_session, system_session
from kita.models import Channel, Job, MoneyEvent, Order, Payout, SyncRun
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


# 7 AM on December 1 in Manila is still November 30 in UTC.
EARLY = datetime(2026, 11, 30, 23, 0, tzinfo=UTC)


def test_payments_land_on_the_manila_date() -> None:
    ts = int(EARLY.timestamp())
    pay = pm_payment(1)
    pay["attributes"]["paid_at"] = ts  # type: ignore[index]
    out = {"id": "po_1", "attributes": {"amount": 100, "paid_at": ts, "created_at": ts}}
    b = PayMongoConnector("sk_x").normalize([{**pay, "_stage": "payments"}, {**out, "_stage": "payouts"}])
    x = XenditConnector("xnd_x").normalize([{"id": "t", "amount": 10, "created": "2026-11-30T23:00:00Z",
                                             "fee": {"xendit_fee": 1}}])
    days = [e.occurred_on for e in b.events + x.events] + [b.payouts[0].paid_on]
    assert days == [date(2026, 12, 1)] * 5


def test_two_payments_with_one_reference_both_count(make_seller: Callable[[str], UUID]) -> None:
    one, two = pm_payment(1), pm_payment(2)
    two["attributes"]["external_reference_number"] = "WEB-1"  # type: ignore[index]
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="paymongo", display_name="PayMongo")
        db.add(ch)
        db.flush()
        for _ in range(2):  # reading them again adds nothing
            upsert_batch(db, ch, PayMongoConnector("sk_x").normalize(
                [{**one, "_stage": "payments"}, {**two, "_stage": "payments"}]))
        assert db.scalar(select(func.sum(MoneyEvent.amount_centavos))) == 2 * 143_250
        assert db.scalar(select(func.count()).select_from(Order)) == 1


def test_rows_from_earlier_syncs_are_corrected_not_doubled(make_seller: Callable[[str], UUID]) -> None:
    pay = pm_payment(1)
    pay["attributes"]["paid_at"] = int(EARLY.timestamp())  # type: ignore[index]
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="paymongo", display_name="PayMongo")
        db.add(ch)
        db.flush()
        order = Order(seller_id=sid, channel_id=ch.id, external_id="WEB-1", placed_at=EARLY,
                      placed_on=date(2026, 12, 1), completed_on=date(2026, 12, 1), status="completed",
                      payment_method="card", gross_centavos=150_000, platform_voucher_centavos=0)
        db.add(order)
        db.flush()
        for type_, amount in [("sale", 150_000), ("transaction_fee", -5_250)]:
            db.add(MoneyEvent(seller_id=sid, channel_id=ch.id, order_id=order.id, type=type_,
                              amount_centavos=amount, occurred_on=date(2026, 11, 30),
                              external_key=f"WEB-1:{type_}", meta={"source": "sync"}))
        db.flush()
        upsert_batch(db, ch, PayMongoConnector("sk_x").normalize([{**pay, "_stage": "payments"}]))
        db.expire_all()
        rows = {e.external_key: (e.amount_centavos, e.occurred_on) for e in db.scalars(select(MoneyEvent))}
        assert rows == {"pay_1:sale": (150_000, date(2026, 12, 1)),
                        "pay_1:transaction_fee": (-6_750, date(2026, 12, 1))}


@respx.mock
def test_paymongo_payout_pages_and_only_deposited_ones() -> None:
    def payout(i: int, status: str) -> dict[str, object]:
        return {"id": f"po_{i}", "attributes": {
            "amount": 100, "net_amount": 100, "status": status, "created_at": T0 - i,
            "status_updated_at": T0, "last_payout_transfer": {"reference_number": f"REF{i}"}}}

    respx.get("https://api.paymongo.com/v1/payments").mock(
        return_value=httpx.Response(200, json={"data": [], "has_more": False}))
    route = respx.get("https://api.paymongo.com/v1/payouts").mock(side_effect=[
        httpx.Response(200, json={"data": [payout(1, "in_transit"), payout(2, "deposited")],
                                  "pagination": {"next_cursor": "c2"}}),
        httpx.Response(200, json={"data": [payout(3, "cancelled"), payout(4, "deposited")],
                                  "pagination": {"next_cursor": None}})])
    c = PayMongoConnector("sk_x")
    page = c.fetch({"stage": "payments", "after": "pay_9", "seen": {}})  # a cursor from before
    found = []
    while page.has_more:
        page = c.fetch(page.next_cursor)
        found += c.normalize(page.items).payouts
    assert [(p.external_id, p.reference) for p in found] == [("po_2", "REF2"), ("po_4", "REF4")]
    assert route.calls[1].request.url.params["after"] == "c2"


def test_paymongo_fee_includes_everything_kept() -> None:
    pay = pm_payment(1)
    pay["attributes"].update(fee=5_250, foreign_fee=1_500)  # type: ignore[attr-defined]
    batch = PayMongoConnector("sk_x").normalize([{**pay, "_stage": "payments"}])
    assert [e.amount_centavos for e in batch.events] == [150_000, -6_750]
    del pay["attributes"]["net_amount"]  # type: ignore[attr-defined]
    batch = PayMongoConnector("sk_x").normalize([{**pay, "_stage": "payments"}])
    assert batch.events[1].amount_centavos == -6_750


def shopify_order(status: str, currency: str = "PHP", qty: int = 1) -> dict[str, object]:
    return {"name": "#1001", "createdAt": "2026-11-20T04:00:00Z", "displayFinancialStatus": status,
            "cancelledAt": None, "totalPriceSet": {"shopMoney": {"amount": "1299.00", "currencyCode": currency}},
            "lineItems": {"nodes": [{"sku": "S1", "title": "Tote", "quantity": qty,
                                     "originalUnitPriceSet": {"shopMoney": {"amount": "1299.00"}}}]}}


def test_other_currencies_are_refused() -> None:
    pay = pm_payment(1)
    pay["attributes"]["currency"] = "USD"  # type: ignore[index]
    for read in (
        lambda: PayMongoConnector("sk_x").normalize([{**pay, "_stage": "payments"}]),
        lambda: XenditConnector("xnd_x").normalize([{"id": "t", "amount": 10, "currency": "IDR", "created": "2026-11-20T04:00:00Z"}]),
        lambda: ShopifyConnector("a.myshopify.com", "t").normalize([shopify_order("PAID", "USD")]),
    ):
        with pytest.raises(ConnectorError, match="only records pesos"):
            read()


def test_shopify_orders_follow_later_changes(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    shop = ShopifyConnector("a.myshopify.com", "t")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="shopify", display_name="Website")
        db.add(ch)
        db.flush()
        for given, stored in [("PENDING", "in_transit"), ("PAID", "completed"), ("REFUNDED", "returned"),
                              ("VOIDED", "cancelled")]:
            upsert_batch(db, ch, shop.normalize([shopify_order(given)]))
            db.expire_all()
            order = db.scalars(select(Order)).one()
            assert order.status == stored
            assert (order.completed_on is not None) == (stored == "completed")
    # A line reduced to nothing isn't an order line.
    assert shop.normalize([shopify_order("PAID", qty=0)]).orders[0].lines == []


@pytest.mark.parametrize("shop", ["evil.com/x.myshopify.com", "x.myshopify.com.evil.com", "a@b.myshopify.com", ".myshopify.com"])
def test_the_shopify_token_only_goes_to_shopify(shop: str) -> None:
    with pytest.raises(ConnectorError):
        ShopifyConnector(shop, "shpat_x")


def test_reconnecting_keeps_the_channel(client: TestClient, make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.factories import add_user

    monkeypatch.setattr(get_settings(), "fernet_key", Fernet.generate_key().decode())
    sid = make_seller("A")
    add_user(sid, "a@example.com")
    client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "pass-1234"})
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}

    def connect(**body: str) -> str:
        r = client.post("/api/v1/channels/connect", json=body, headers=h)
        assert r.status_code == 200, r.text
        return str(r.json()["id"])

    first = connect(kind="paymongo", display_name="PayMongo", secret_key="sk_test_old")
    with seller_session(sid) as db:
        db.execute(update(Channel).where(Channel.id == UUID(first)).values(
            last_error="rejected", sync_cursor={"after": "pay_9"}))
    assert connect(kind="paymongo", display_name="PayMongo", secret_key="sk_test_new") == first
    with seller_session(sid) as db:
        ch = db.get(Channel, UUID(first))
        assert ch is not None and ch.last_error is None and ch.sync_cursor == {"after": "pay_9"}

    store = connect(kind="shopify", display_name="Website (Shopify)", shop="https://One.myshopify.com/admin", token="t1")
    assert connect(kind="shopify", display_name="Website (Shopify)", shop="one.myshopify.com", token="t2") == store
    assert connect(kind="shopify", display_name="Website (Shopify)", shop="two.myshopify.com", token="t3") != store
    bad = client.post("/api/v1/channels/connect", headers=h, json={
        "kind": "shopify", "display_name": "S", "shop": "evil.com/x.myshopify.com", "token": "t"})
    assert bad.status_code == 422


def test_a_sync_cut_off_by_a_restart_runs_again(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="xendit", display_name="Xendit")  # no credentials: a no-op
        db.add(ch)
        db.flush()
        cid = ch.id
    enqueue_sync(sid, cid)
    job = claim()
    assert job is not None
    assert drain() == 0 and enqueue_sync(sid, cid) is False  # it may still be running
    with system_session() as db:
        db.execute(update(Job).where(Job.id == job["id"]).values(
            run_after=datetime.now(UTC) - timedelta(hours=2)))
    assert drain() == 1
    assert enqueue_sync(sid, cid) is True
