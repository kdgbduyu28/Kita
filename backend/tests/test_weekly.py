from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from kita.config import get_settings
from kita.db import seller_session, system_session
from kita.demo.reset import reset_demo
from kita.domain.weekly import weekly_summary
from kita.integrations import webhook
from kita.models import ExceptionRow, Job, Seller
from kita.worker import drain, enqueue_weekly_summaries
from tests.factories import add_user

SUNDAY = date(2026, 12, 20)


def _exc(sid: UUID, key: str, kind: str, amount: int, created: datetime, **extra: Any) -> ExceptionRow:
    return ExceptionRow(seller_id=sid, kind=kind, key=key, severity="high", title=f"T-{key}",
                        amount_centavos=amount, detected_on=created.date(), created_at=created, **extra)


def test_counts_the_manila_week_and_only_money_in_totals(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    monday = datetime(2026, 12, 13, 16, 0, tzinfo=UTC)  # 00:00 on Mon Dec 14 in Manila
    with seller_session(sid) as db:
        db.add_all([
            _exc(sid, "in", "payout_mismatch", 120_400, monday),
            _exc(sid, "before", "missing_deposit", 50_000, monday - timedelta(seconds=1)),
            _exc(sid, "look", "missing_2307", 99_900, monday),
            _exc(sid, "done", "duplicate_fee", 1_000, monday - timedelta(days=30),
                 status="resolved", resolved_at=monday + timedelta(days=1)),
            _exc(sid, "ignored", "stuck_cod", 7_000, monday - timedelta(days=30), status="ignored",
                 resolved_at=monday + timedelta(days=1)),
        ])
        db.flush()
        s = weekly_summary(db, SUNDAY)
    assert (s.week_start, s.week_end) == (date(2026, 12, 14), SUNDAY)
    assert (s.new_count, s.new_amount) == (2, 120_400)
    assert (s.settled_count, s.settled_amount) == (1, 1_000)
    assert (s.open_count, s.open_amount) == (3, 170_400)
    assert [t["title"] for t in s.top_open] == ["T-in", "T-before"]
    assert [k.kind for k in s.open_by_kind] == ["payout_mismatch", "missing_deposit", "missing_2307"]
    assert "Dec 14 to Dec 20, 2026" in s.text and "\u20b11,704.00 to recover" in s.text


def test_an_overpaid_payout_has_nothing_to_recover(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        db.add(_exc(sid, "over", "payout_mismatch", -90_000, datetime(2026, 12, 16, tzinfo=UTC)))
        db.flush()
        s = weekly_summary(db, SUNDAY)
    assert (s.open_count, s.open_amount, s.top_open) == (1, 0, [])
    assert s.open_by_kind[0].amount == 0


def test_demo_chases_the_missing_2307_until_ignored(db_url: str) -> None:
    sid, _ = reset_demo(7)
    with seller_session(sid) as db:
        missing = weekly_summary(db, SUNDAY).missing_2307s
        assert [(m.channel, m.period) for m in missing] == [("Lazada", "2026-Q3")]
        assert missing[0].withheld > 0 and missing[0].days_since_quarter_end > 30
        db.execute(update(ExceptionRow).where(ExceptionRow.kind == "missing_2307").values(status="ignored"))
        assert weekly_summary(db, SUNDAY).missing_2307s == []


def test_quiet_week_says_so(make_seller: Callable[[str], UUID]) -> None:
    with seller_session(make_seller("A")) as db:
        s = weekly_summary(db, SUNDAY)
    assert s.quiet and "Nothing to chase" in s.text


def test_api_returns_the_summary(client: TestClient, db_url: str) -> None:
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    body = client.get("/api/v1/exceptions/weekly").json()
    assert body["open_count"] > 0 and body["missing_2307s"][0]["channel"] == "Lazada"


@pytest.fixture
def sent(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    monkeypatch.setattr(get_settings(), "webhook_url", "http://hook.test")
    out: list[tuple[str, dict[str, Any]]] = []
    monkeypatch.setattr(webhook, "send_weekly", lambda shop, s: out.append((shop, s)) is None)
    return out


def _old_seller(make_seller: Callable[[str], UUID], name: str) -> UUID:
    sid = make_seller(name)
    add_user(sid, f"{name.lower()}@example.com")
    with system_session() as db:
        db.execute(update(Seller).where(Seller.id == sid).values(created_at=datetime(2026, 1, 1, tzinfo=UTC)))
    return sid


def test_sent_once_a_week_to_real_sellers_with_news(
    make_seller: Callable[[str], UUID], sent: list[tuple[str, dict[str, Any]]]
) -> None:
    reset_demo(7)
    busy, _quiet = _old_seller(make_seller, "Busy"), _old_seller(make_seller, "Quiet")
    with seller_session(busy) as db:
        db.add(_exc(busy, "x", "missing_deposit", 5_000, datetime(2026, 12, 16, tzinfo=UTC)))
    monday = date(2026, 12, 21)
    assert enqueue_weekly_summaries(monday) == 2
    assert enqueue_weekly_summaries(monday) == 0
    assert drain() == 2
    assert enqueue_weekly_summaries(monday + timedelta(days=6)) == 0  # still the same week to report
    assert [(shop, s["week_end"]) for shop, s in sent] == [("Busy", SUNDAY)]
    assert enqueue_weekly_summaries(monday + timedelta(days=7)) == 2


def test_not_queued_without_a_webhook_or_for_a_new_seller(
    make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = make_seller("New")
    add_user(sid, "new@example.com")
    assert enqueue_weekly_summaries(date(2026, 12, 21)) == 0  # no webhook
    monkeypatch.setattr(get_settings(), "webhook_url", "http://hook.test")
    assert enqueue_weekly_summaries(date(2020, 1, 6)) == 0  # joined after that week


def test_a_failed_send_is_retried(
    make_seller: Callable[[str], UUID], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "webhook_url", "http://hook.test")
    monkeypatch.setattr(webhook, "send_weekly", lambda shop, s: False)
    sid = _old_seller(make_seller, "Busy")
    with seller_session(sid) as db:
        db.add(_exc(sid, "x", "missing_deposit", 5_000, datetime(2026, 12, 16, tzinfo=UTC)))
    enqueue_weekly_summaries(date(2026, 12, 21))
    drain(max_jobs=1)
    with system_session() as db:
        job = db.scalar(select(Job).where(Job.kind == "weekly_summary"))
        assert job is not None and job.status == "queued" and "webhook" in (job.last_error or "")
