"""The TikTok Shop connector against a fake TikTok with invented data."""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from functools import partial
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from kita.config import get_settings
from kita.connectors.base import ConnectorError, RetryableError
from kita.connectors.tiktok import UNEXPLAINED, centavos, order_parts, settled_day, sign
from kita.connectors.tiktok_auth import check_state, exchange_code, fresh_credentials, new_state
from kita.connectors.tiktok_sync import sync_tiktok
from kita.crypto import decrypt, encrypt
from kita.db import seller_session
from kita.domain.ledger_queries import list_events
from kita.domain.overview import month_overview
from kita.domain.reconciliation import check_payout_sums, find_duplicate_fees
from kita.imports.importer import apply_import
from kita.imports.read import Table
from kita.imports.schema import ColumnMapping, Mapping, TargetField
from kita.models import Channel, MoneyEvent, Order, Payout, SyncRun
from kita.worker import enqueue_due_syncs
from tests.factories import add_user
from tests.fake_tiktok import (
    DAY,
    KEY,
    SECRET,
    SERVICE,
    TODAY,
    FakeTikTok,
    order_txn,
    sale_txn,
    statement,
)

HEADERS = ["Order/adjustment ID", "Settlement time", "Subtotal before discounts",
           "Seller discounts", "Platform commission fee", "Transaction fee", "Refund subtotal",
           "Withholding tax", "Total settlement amount"]
MAPPING = Mapping(columns=[
    ColumnMapping(field=f, source=h, confidence=1) for f, h in zip([
        TargetField.order_external_id, TargetField.settled_on, TargetField.gross,
        TargetField.seller_voucher, TargetField.commission, TargetField.transaction_fee,
        TargetField.refund, TargetField.withholding_tax, TargetField.net], HEADERS, strict=True)
], date_format="%Y/%m/%d")


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "tiktok_app_key", KEY)
    monkeypatch.setattr(s, "tiktok_app_secret", SECRET)
    monkeypatch.setattr(s, "tiktok_service_id", SERVICE)
    monkeypatch.setattr(s, "fernet_key", Fernet.generate_key().decode())


def creds(**over: Any) -> dict[str, Any]:
    return {"access_token": "access-0", "refresh_token": "refresh-0",
            "access_expires_at": int(time.time()) + 5 * DAY,
            "refresh_expires_at": int(time.time()) + 300 * DAY,
            "shop_id": "700", "shop_cipher": "PH_cipher", "currency": "PHP", **over}


def connected(sid: UUID, **over: Any) -> UUID:
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="tiktok", display_name="TikTok Shop",
                     credentials=encrypt(creds(**over)))
        db.add(ch)
        db.flush()
        return ch.id


def sync(sid: UUID, cid: UUID, fake: FakeTikTok) -> None:
    sync_tiktok(sid, cid, client=fake.client, sleep=lambda s: None)


def events(sid: UUID) -> list[tuple[str, int]]:
    with seller_session(sid) as db:
        return sorted((e.type, e.amount_centavos) for e in db.scalars(select(MoneyEvent)))


def last_run(sid: UUID) -> SyncRun:
    with seller_session(sid) as db:
        run = db.scalars(select(SyncRun).order_by(SyncRun.started_at.desc()).limit(1)).one()
        db.expunge(run)
        return run


def upload(sid: UUID, cid: UUID, *rows: list[str]) -> Any:
    with seller_session(sid) as db:
        ch = db.get(Channel, cid)
        assert ch is not None
        return apply_import(db, sid, ch, Table(headers=HEADERS, rows=list(rows), header_row=0),
                            MAPPING)


def report_day(days_ago: int) -> str:
    return f"{settled_day(TODAY - days_ago * DAY):%Y/%m/%d}"


def sale_row(days_ago: int = 5, order: str = "5760001") -> list[str]:
    return [order, report_day(days_ago), "1000.00", "-100.00", "-60.00", "-30.00", "0", "0",
            "810.00"]


SALE = sorted([("sale", 100_000), ("seller_voucher", -10_000), ("commission", -6_000),
               ("transaction_fee", -3_000)])


# --- signing and money ---------------------------------------------------------------------

def test_signature_matches_the_official_worked_example() -> None:
    # From partner.tiktokshop.com/docv2/page/sign-your-api-request
    params = {"timestamp": "1623812664", "app_key": "29a39d", "sign": "x", "access_token": "y"}
    assert sign("/authorization/202309/shops", params, "e59af819cc") == (
        "b596b73e0cc6de07ac26f036364178ab16b0a907af13d43f0a0cd2345f582dc8")


def test_amounts_are_exact() -> None:
    assert [centavos(v) for v in ("1234.56", "-0.10", "7", "", "0 ")] == [123_456, -10, 700, 0, 0]
    for bad in ("1.005", "abc", None, 1.5, "NaN"):
        with pytest.raises(ConnectorError):
            centavos(bad)


def test_unknown_lines_and_gaps_stay_visible() -> None:
    parts, net = order_parts(order_txn(
        "T", "O", "85.00",
        revenue={"subtotal_before_discount_amount": "100"},
        fee={"platform_commission_amount": "-5", "affiliate_commission_amount_before_pit": "-3",
             "brand_new_fee_amount": "-4"},
        tax={"some_income_tax_withheld": "-1", "some_other_tax": "-2"}))
    got = {(p.type, tuple(p.fields)): p.amount_centavos for p in parts}
    assert got == {
        ("sale", ("subtotal_before_discount_amount",)): 10_000,
        ("commission", ("platform_commission_amount",)): -500,
        ("withholding_tax", ("some_income_tax_withheld",)): -100,
        ("adjustment", ("brand_new_fee_amount",)): -400,
        ("adjustment", ("some_other_tax",)): -200,
        ("adjustment", (UNEXPLAINED,)): -300,
    }
    assert sum(p.amount_centavos for p in parts) == net == 8_500


# --- syncing -------------------------------------------------------------------------------

def test_pages_statements_transactions_and_payments(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok(page_size=1)
    fake.add(statement("S1", 6, "P1"), sale_txn("T1", "5760001"), sale_txn("T2", "5760002"))
    fake.add(statement("S2", 5, "P1"), sale_txn("T3", "5760003"))
    fake.pay("P1", "2430.00", 4)
    sync(sid, cid, fake)
    assert last_run(sid).status == "ok"
    assert events(sid) == sorted(SALE * 3)
    with seller_session(sid) as db:
        payout = db.scalars(select(Payout)).one()
        assert payout.amount_centavos == 243_000
        assert check_payout_sums(db) == []  # every event is linked and they add up
        order = db.scalars(select(Order).order_by(Order.external_id).limit(1)).one()
        assert order.gross_centavos == 100_000
        event = db.scalars(select(MoneyEvent).limit(1)).one()
        assert event.occurred_on in (settled_day(TODAY - 6 * DAY), settled_day(TODAY - 5 * DAY))


def test_second_sync_starts_from_the_saved_position_and_adds_nothing(
    make_seller: Callable[[str], UUID],
) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S0", 40, "P0"), sale_txn("T0", "5760000"))
    fake.add(statement("S1", 2, "P1"), sale_txn())
    sync(sid, cid, fake)
    before = events(sid)
    fake.requests.clear()
    sync(sid, cid, fake)
    assert events(sid) == before and last_run(sid).created == 0
    since = int(fake.paths("/finance/202309/statements")[0].url.params["statement_time_ge"])
    assert TODAY - 4 * DAY < since <= TODAY - 2 * DAY  # the overlap, not the whole history
    assert not fake.paths("S0")


def test_an_unpaid_statement_is_read_again_until_it_is_paid(
    make_seller: Callable[[str], UUID],
) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 10, "", "PROCESSING"), sale_txn())
    sync(sid, cid, fake)
    with seller_session(sid) as db:
        assert db.scalar(select(func.count()).select_from(Payout)) == 0
    fake.statements[0].update(payment_status="PAID", payment_id="P1")
    fake.pay("P1", "810.00", 1)
    sync(sid, cid, fake)
    with seller_session(sid) as db:
        assert check_payout_sums(db) == []
        assert db.scalar(select(func.count()).select_from(Payout)) == 1
        assert {e.payout_id is None for e in db.scalars(select(MoneyEvent))} == {False}
    assert events(sid) == SALE


def test_late_change_updates_in_place(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 1), sale_txn())
    sync(sid, cid, fake)
    changed = sale_txn()
    changed["settlement_amount"] = "800.00"
    changed["fee_tax_breakdown"]["fee"] = {"platform_commission_amount": "-100"}
    fake.transactions["S1"] = [changed]
    sync(sid, cid, fake)
    assert events(sid) == sorted([("sale", 100_000), ("seller_voucher", -10_000),
                                  ("commission", -10_000)])


def test_refund_adjustment_and_unknown_fee(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 9), sale_txn())
    fake.add(statement("S2", 3), order_txn(
        "T2", "5760001", "-945.00",
        revenue={"refund_subtotal_before_discount_amount": "-1000",
                 "seller_discount_refund_amount": "100"},
        shipping={"return_shipping_fee_amount": "-95"},
        fee={"platform_commission_amount": "60", "brand_new_fee_amount": "-10"}),
        {"id": "T3", "type": "LOGISTICS_REIMBURSEMENT", "adjustment_id": "A1",
         "adjustment_order_id": "5760001", "adjustment_amount": "50.00"})
    sync(sid, cid, fake)
    assert events(sid) == sorted([
        *SALE, ("refund", -100_000), ("seller_voucher", 10_000), ("return_shipping", -9_500),
        ("commission", 6_000), ("adjustment", -1_000), ("adjustment", 5_000)])
    with seller_session(sid) as db:
        shown = {e.detail for e in list_events(db, types=["adjustment"]).items}
        assert shown == {"TikTok: brand new fee", "TikTok: logistics reimbursement"}
        assert find_duplicate_fees(db) == []  # commission given back isn't a second charge


def test_rate_limits_and_server_errors_are_retried(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    fake.queued = [fake.error(36009002, 429, **{"retry-after": "7"}), fake.error(36009002),
                   httpx.Response(503, text="busy")]
    waits: list[float] = []
    sync_tiktok(sid, cid, client=fake.client, sleep=waits.append)
    assert waits[0] == 7.0 and len(waits) == 3
    assert last_run(sid).status == "ok" and last_run(sid).retries == 3 and events(sid) == SALE


def test_an_interrupted_sync_resumes_where_it_stopped(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 6), sale_txn("T1", "5760001"))
    fake.add(statement("S2", 5), sale_txn("T2", "5760002"))
    real = fake.handle

    def down_at_s2(r: httpx.Request) -> httpx.Response:
        return httpx.Response(500) if "/S2/" in r.url.path else real(r)

    with pytest.raises(RuntimeError):  # so the job queue backs off and retries
        sync_tiktok(sid, cid, client=httpx.Client(transport=httpx.MockTransport(down_at_s2)),
                    sleep=lambda s: None)
    assert events(sid) == SALE and last_run(sid).status == "failed"
    fake.requests.clear()
    sync(sid, cid, fake)
    assert events(sid) == sorted(SALE * 2) and not fake.paths("/S1/")


def test_a_stale_saved_page_token_restarts_that_list(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    with seller_session(sid) as db:
        ch = db.get(Channel, cid)
        assert ch is not None
        ch.sync_cursor = {"stage": "transactions", "page": "stale", "since": TODAY - 9 * DAY,
                          "until": TODAY, "queue": [["S1", TODAY - 5 * DAY, ""]]}
    fake.queued = [fake.error(36009999, 400)]
    sync(sid, cid, fake)
    assert last_run(sid).status == "ok" and events(sid) == SALE


# --- tokens --------------------------------------------------------------------------------

def stored_creds(sid: UUID, cid: UUID) -> dict[str, Any]:
    with seller_session(sid) as db:
        secret = db.scalar(select(Channel.credentials).where(Channel.id == cid))
        assert secret
        return decrypt(secret)


def test_expiring_token_is_renewed_and_the_rotated_pair_saved(
    make_seller: Callable[[str], UUID],
) -> None:
    sid = make_seller("A")
    cid = connected(sid, access_expires_at=int(time.time()) + 60)
    fake = FakeTikTok()
    sync(sid, cid, fake)
    assert fake.refreshes == 1
    saved = stored_creds(sid, cid)
    assert (saved["access_token"], saved["refresh_token"]) == ("access-1", "refresh-1")


def test_two_syncs_at_once_spend_one_refresh_token(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid, access_expires_at=int(time.time()) - 1)
    fake = FakeTikTok(refresh_delay=0.3)
    with ThreadPoolExecutor(2) as pool:
        got = list(pool.map(lambda _: fresh_credentials(sid, cid, client=fake.client), range(2)))
    assert fake.refreshes == 1
    assert [g and g["access_token"] for g in got] == ["access-1", "access-1"]


def test_a_rejected_token_is_renewed_once(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid, access_token="revoked-early")
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    sync(sid, cid, fake)
    assert fake.refreshes == 1 and last_run(sid).status == "ok" and events(sid) == SALE


def test_dead_authorization_asks_to_reconnect_and_stops_syncing(
    make_seller: Callable[[str], UUID], caplog: pytest.LogCaptureFixture,
) -> None:
    sid = make_seller("A")
    cid = connected(sid, access_expires_at=0, refresh_token="used-up")
    fake = FakeTikTok()
    with caplog.at_level(logging.DEBUG):
        sync(sid, cid, fake)  # recorded, not raised: retrying can't help
    with seller_session(sid) as db:
        ch = db.get(Channel, cid)
        assert ch is not None and ch.status == "reconnect"
        assert (ch.last_error or "").startswith("Reconnect needed")
        text = f"{ch.last_error} {last_run(sid).error} {caplog.text}"
    for secret in (SECRET, "used-up", "access-0"):
        assert secret not in text
    assert enqueue_due_syncs() == 0


def test_a_temporary_refresh_failure_is_retried(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid, access_expires_at=0)
    down = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(502)))
    with pytest.raises(RetryableError):
        fresh_credentials(sid, cid, client=down)
    with pytest.raises(RuntimeError):
        sync_tiktok(sid, cid, client=down, sleep=lambda s: None)
    assert stored_creds(sid, cid)["refresh_token"] == "refresh-0"
    with seller_session(sid) as db:
        assert db.scalar(select(Channel.status).where(Channel.id == cid)) == "active"


# --- report files and the live sync --------------------------------------------------------

def test_report_first_then_connect(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    # The report dates it a day later, and names the withholding, which the API here doesn't.
    row = ["5760001", report_day(4), "1000.00", "-100.00", "-60.00", "-25.00", "0", "-5.00",
           "810.00"]
    assert upload(sid, cid, row, sale_row(200, "5750009")).imported_events == 9
    before = events(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 5, "P1"), sale_txn())
    fake.pay("P1", "810.00", 4)
    sync(sid, cid, fake)
    assert events(sid) == before  # nothing added, and the seller's own categories kept
    assert last_run(sid).created == 1  # only the payout
    with seller_session(sid) as db:
        assert check_payout_sums(db) == []  # the report's events now belong to the payout
        assert db.scalar(select(func.count()).select_from(Order)) == 2
    sync(sid, cid, fake)
    assert events(sid) == before
    assert upload(sid, cid, row).imported_events == 0


@pytest.mark.parametrize("spelled", ["'5760001", '="5760001"', "5760001.00"])
def test_an_order_number_an_older_import_kept_quoted(
    make_seller: Callable[[str], UUID], spelled: str
) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    upload(sid, cid, sale_row())
    before = events(sid)
    with seller_session(sid) as db:
        order = db.scalars(select(Order)).one()
        for e in db.scalars(select(MoneyEvent)):
            e.external_key = e.external_key.replace("5760001", spelled, 1)
        order.external_id = spelled
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    sync(sid, cid, fake)
    assert events(sid) == before
    with seller_session(sid) as db:
        assert db.scalars(select(Order.external_id)).all() == ["5760001"]
    assert upload(sid, cid, sale_row()).imported_events == 0


def test_connect_first_then_report(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    sync(sid, cid, fake)
    result = upload(sid, cid, sale_row(4), sale_row(200, "5750009"))
    assert (result.imported_events, result.already_present) == (4, 4)
    assert events(sid) == sorted(SALE * 2)


def test_report_with_other_figures_is_replaced(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    upload(sid, cid, ["5760001", report_day(5), "1000.00", "0", "-60.00", "0", "0", "0", "940.00"])
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    sync(sid, cid, fake)
    assert events(sid) == SALE


def test_a_later_refund_doesnt_replace_the_reports_sale(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    upload(sid, cid, sale_row(5))
    fake = FakeTikTok()
    fake.add(statement("S2", 4), order_txn(
        "T2", "5760001", "-900.00", revenue={"refund_subtotal_before_discount_amount": "-1000",
                                             "seller_discount_refund_amount": "100"}))
    sync(sid, cid, fake)
    assert events(sid) == sorted([*SALE, ("refund", -100_000), ("seller_voucher", 10_000)])
    # The same refund in a report uploaded afterwards is recognised too.
    refund = ["5760001", report_day(4), "0", "100.00", "0", "0", "-1000.00", "0", "-900.00"]
    assert upload(sid, cid, refund).imported_events == 0


# --- isolation, the API and logs -----------------------------------------------------------

def test_sellers_stay_apart(make_seller: Callable[[str], UUID]) -> None:
    a, b = make_seller("A"), make_seller("B")
    cid_a, cid_b = connected(a), connected(b)
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    sync(a, cid_a, fake)
    assert events(a) == SALE and events(b) == []
    fake.requests.clear()
    sync(b, cid_a, fake)  # another seller's channel id finds nothing and calls nobody
    assert fake.requests == [] and events(b) == []
    sync(b, cid_b, fake)  # the same order numbers don't collide
    assert events(b) == SALE and events(a) == SALE


def test_state_is_bound_to_seller_browser_and_time() -> None:
    sid = uuid4()
    state, nonce = new_state(sid, now=1_000)
    assert check_state(state, sid, nonce, now=1_100)
    assert not check_state(state, uuid4(), nonce, now=1_100)
    assert not check_state(state, sid, None, now=1_100)
    assert not check_state(state, sid, "other", now=1_100)
    assert not check_state(state, sid, nonce, now=1_000 + 31 * 60)
    assert not check_state(state[:-1] + ("0" if state[-1] != "0" else "1"), sid, nonce, now=1_100)
    assert not check_state("nonsense", sid, nonce, now=1_100)


def _login(client: TestClient, sid: UUID, email: str) -> dict[str, str]:
    add_user(sid, email)
    client.post("/api/v1/auth/login", json={"email": email, "password": "pass-1234"})
    return {"X-CSRF-Token": client.cookies["kita_csrf"]}


def test_connect_callback_and_disconnect(
    client: TestClient, make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch,
) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        db.add(Channel(seller_id=sid, kind="tiktok", display_name="TikTok Shop"))
    h = _login(client, sid, "a@example.com")
    fake = FakeTikTok()
    monkeypatch.setattr("kita.api.tiktok.exchange_code", partial(exchange_code, client=fake.client))

    def authorize(code: str = "good-code", state: str | None = None) -> str:
        url = httpx.URL(client.get("/api/v1/tiktok/connect").json()["url"])
        assert url.host == "services.tiktokshop.com" and url.params["service_id"] == SERVICE
        r = client.get("/api/v1/tiktok/callback", follow_redirects=False,
                       params={"code": code, "state": state or url.params["state"]})
        assert r.status_code == 303
        return r.headers["location"].split("tiktok=")[1]

    assert authorize(state="forged.1.x") == "failed"
    assert authorize(code="used-code") == "failed"
    fake.scopes = ["seller.order.info"]
    assert authorize() == "scope"
    fake.scopes = ["seller.finance.info"]
    fake.shops[0]["region"] = "TH"
    assert authorize() == "shop"
    fake.shops[0]["region"] = "PH"
    assert authorize() == "connected"

    body = client.get("/api/v1/tiktok/status").json()
    assert body["available"] and body["connected"] and not body["needs_reconnect"]
    with seller_session(sid) as db:
        ch = db.scalars(select(Channel)).one()  # the report channel was reused
        assert ch.credentials and "access-0" not in ch.credentials
    fake.shops[0]["id"] = "701"
    assert authorize() == "othershop"

    assert client.post("/api/v1/tiktok/disconnect").status_code == 403  # needs the CSRF header
    assert client.post("/api/v1/tiktok/disconnect", headers=h).json()["connected"] is False
    with seller_session(sid) as db:
        assert db.scalars(select(Channel)).one().credentials is None


def test_hidden_until_configured(
    client: TestClient, make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch,
) -> None:
    _login(client, make_seller("A"), "a@example.com")
    monkeypatch.setattr(get_settings(), "tiktok_app_secret", "")
    assert client.get("/api/v1/tiktok/status").json()["available"] is False
    assert client.get("/api/v1/tiktok/connect").status_code == 503


def test_httpx_does_not_log_urls(caplog: pytest.LogCaptureFixture) -> None:
    fake = FakeTikTok()
    with caplog.at_level(logging.DEBUG):
        exchange_code("good-code", fake.client)
    assert SECRET not in caplog.text and "good-code" not in caplog.text


def test_overview_counts_a_connected_shop_once(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    cid = connected(sid)
    upload(sid, cid, sale_row(5))
    fake = FakeTikTok()
    fake.add(statement("S1", 5), sale_txn())
    sync(sid, cid, fake)
    day: date = (datetime.fromtimestamp(TODAY, tz=UTC) - timedelta(days=6)).date()
    with seller_session(sid) as db:
        assert month_overview(db, day.replace(day=1)).gross_sales == 100_000
