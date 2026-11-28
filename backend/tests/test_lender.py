from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from sqlalchemy import update

from kita.db import seller_session, system_session
from kita.demo.reset import reset_demo
from kita.domain.capacity import borrowing_capacity
from kita.domain.forecast import backtest, baseline_forecast
from kita.models import ShareLink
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
