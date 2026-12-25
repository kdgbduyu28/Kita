from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, update

from kita.db import seller_session, system_session
from kita.demo.reset import reset_demo
from kita.domain.capacity import borrowing_capacity
from kita.domain.forecast import backtest, baseline_forecast
from kita.models import Forecast, ShareLink
from tests.factories import build_shop


def test_baseline_forecast_shape() -> None:
    lo, mid, hi = baseline_forecast([100.0] * 10 + [200.0] * 4, 13)
    assert len(mid) == 13 and mid[0] == 200.0 and lo[0] <= mid[0] <= hi[0]
    assert backtest([100.0] * 5, baseline_forecast) is None


def test_capacity_needs_history(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    build_shop(sid, "a@example.com")
    with seller_session(sid) as db:
        c = borrowing_capacity(db, date(2026, 12, 15))
        assert c.enough_history is False and c.capacity == 0


def test_demo_capacity_is_positive_and_explained(db_url: str) -> None:
    sid, _ = reset_demo(7)
    with seller_session(sid) as db:
        c = borrowing_capacity(db, date(2026, 11, 28))
    assert c.enough_history and c.capacity > 0
    assert 0.5 <= c.stability <= 1 and 0 < c.reliability < 1
    assert [x.label for x in c.lines][-1] == "Borrowing capacity"
    assert len(c.months) == 6 and c.months[-1][0] == "2026-10"


def test_share_link_lifecycle(client: TestClient, db_url: str) -> None:
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    link = client.post("/api/v1/share-links", json={"label": "BPI", "days": 7}, headers=h).json()
    token = link["url"].rsplit("/", 1)[1]
    public = TestClient(client.app)  # no cookies: a lender's browser
    report = public.get(f"/api/v1/lender/reports/{token}")
    assert report.status_code == 200
    body = report.text.lower()
    for field in ("buyer", "customer", "address", "phone", "email"):
        assert field not in body
    assert report.json()["capacity"]["capacity"] > 0
    pdf = public.get(f"/api/v1/lender/reports/{token}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    views = client.get("/api/v1/share-links").json()[0]["views"]
    assert views == 2
    client.post(f"/api/v1/share-links/{link['id']}/revoke", headers=h)
    assert public.get(f"/api/v1/lender/reports/{token}").status_code == 404
    assert public.get("/api/v1/lender/reports/not-a-token").status_code == 404


def test_expired_link_is_404(client: TestClient, db_url: str) -> None:
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    link = client.post("/api/v1/share-links", json={"label": "x"}, headers=h).json()
    with system_session() as db:
        db.execute(update(ShareLink).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    token = link["url"].rsplit("/", 1)[1]
    assert TestClient(client.app).get(f"/api/v1/lender/reports/{token}").status_code == 404


def _demo_link(client: TestClient) -> tuple[str, str, dict[str, str]]:
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    link = client.post("/api/v1/share-links", json={"label": "x"}, headers=h).json()
    return link["id"], link["url"].rsplit("/", 1)[1], h


def test_report_token_is_random_hashed_and_expiring(client: TestClient, db_url: str) -> None:
    link_id, token, _ = _demo_link(client)
    assert len(token) >= 43  # secrets.token_urlsafe(32): 32 random bytes
    with system_session() as db:
        row = db.get(ShareLink, UUID(link_id))
        assert row is not None
        assert row.token_hash != token.encode() and len(row.token_hash) == 32
        assert row.expires_at > datetime.now(UTC)


def test_report_responses_send_no_referrer(client: TestClient, db_url: str) -> None:
    _, token, _ = _demo_link(client)
    public = TestClient(client.app)
    for path in (f"/api/v1/lender/reports/{token}", f"/api/v1/lender/reports/{token}/pdf",
                 "/api/v1/lender/reports/not-a-real-token-at-all"):
        r = public.get(path)
        assert r.headers["referrer-policy"] == "no-referrer", path
        assert r.headers["cache-control"] == "no-store", path


def test_guessing_report_tokens_is_throttled_per_ip(client: TestClient, db_url: str) -> None:
    _, token, _ = _demo_link(client)
    public = TestClient(client.app)
    guesser = {"cf-connecting-ip": "203.0.113.9"}
    codes = [public.get(f"/api/v1/lender/reports/guess-{i:020d}", headers=guesser).status_code
             for i in range(10)]
    assert codes == [404] * 10
    # Now even a valid token is refused from that address, but not from another.
    blocked = public.get(f"/api/v1/lender/reports/{token}", headers=guesser)
    assert blocked.status_code == 429 and blocked.headers["referrer-policy"] == "no-referrer"
    ok = public.get(f"/api/v1/lender/reports/{token}", headers={"cf-connecting-ip": "192.0.2.7"})
    assert ok.status_code == 200


def test_one_link_is_throttled_when_opened_too_often(
    client: TestClient, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from kita.api import lender

    monkeypatch.setattr(lender, "LENDER_VIEWS_PER_LINK", 2)
    _, token, _ = _demo_link(client)
    public = TestClient(client.app)
    assert [public.get(f"/api/v1/lender/reports/{token}").status_code
            for _ in range(3)] == [200, 200, 429]


def test_a_longer_link_shows_that_many_months(client: TestClient, db_url: str) -> None:
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    link = client.post("/api/v1/share-links", json={"label": "x", "months": 9}, headers=h).json()
    report = client.get(f"/api/v1/lender/reports/{link['url'].rsplit('/', 1)[1]}").json()
    assert len(report["verified_months"]) == 9 and report["verified_months"][-1][0] == "2026-10"
    assert len(report["capacity"]["months"]) == 6  # capacity itself always uses six


def test_forecast_is_the_same_before_and_after_the_nightly_job(client: TestClient, db_url: str) -> None:
    from kita.domain.forecast import compute, store

    sid, _ = reset_demo(7)
    with seller_session(sid) as db:
        db.execute(delete(Forecast))
    client.post("/api/v1/auth/demo")
    live = client.get("/api/v1/forecast").json()
    with seller_session(sid) as db:
        store(db, sid, compute(db))
    stored = client.get("/api/v1/forecast").json()
    assert (live["precomputed"], stored["precomputed"]) == (False, True)
    assert live["total"] == stored["total"]


def test_old_problems_dont_count_against_recent_payouts(make_seller: Callable[[str], UUID]) -> None:
    from kita.models import Channel, ExceptionRow, Payout

    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="shopee", display_name="Shopee")
        db.add(ch)
        db.flush()
        for n, day in enumerate([date(2025, 1, 5), date(2025, 1, 12), date(2026, 10, 5)]):
            p = Payout(seller_id=sid, channel_id=ch.id, external_id=f"P{n}", paid_on=day, amount_centavos=100,
                       destination="bank", reference=f"R{n}")
            db.add(p)
            db.flush()
            if day.year == 2025:
                db.add(ExceptionRow(seller_id=sid, kind="payout_mismatch", key=str(p.id), severity="high", title="T",
                                    amount_centavos=1, evidence={"payout_ids": [str(p.id)]}, detected_on=day))
        db.flush()
        assert borrowing_capacity(db, date(2026, 11, 28)).reliability == 1
