from collections import Counter
from collections.abc import Callable
from datetime import date
from uuid import UUID

from sqlalchemy import select

from kita.db import seller_session
from kita.demo.reset import reset_demo
from kita.demo.types import GroundTruth
from kita.domain.anomaly import robust_z
from kita.domain.reconciliation import run_reconciliation
from kita.models import BankTransaction, Channel, ExceptionRow, MoneyEvent, Payout
from tests.factories import build_shop


def test_finds_every_planted_anomaly(db_url: str, demo_truth: GroundTruth) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        rows = db.scalars(select(ExceptionRow).where(ExceptionRow.status == "open")).all()
    kinds = Counter(r.kind for r in rows)
    for kind in ("payout_mismatch", "combined_deposit", "stuck_cod", "return_without_refund", "duplicate_fee"):
        assert kinds[kind] == 1, (kind, kinds)
    assert kinds["missing_deposit"] == 0
    planted = {a.kind: a.refs for a in demo_truth.anomalies}
    short = next(r for r in rows if r.kind == "payout_mismatch")
    assert short.evidence["payout_ids"] == [planted["short_payout"]["payout_id"]]
    assert short.amount_centavos == 120_400
    assert all(r.explanation and r.explanation_method == "template" for r in rows)


def test_rerun_is_idempotent_and_auto_resolves(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        again = run_reconciliation(db, seller_id, as_of=date(2026, 11, 28))
        assert again.created == 0 and again.auto_resolved == 0
        short = db.scalars(select(ExceptionRow).where(ExceptionRow.kind == "payout_mismatch")).one()
        pid = UUID(short.evidence["payout_ids"][0])
        payout = db.get(Payout, pid)
        assert payout is not None
        payout.amount_centavos += 120_400  # the platform corrected it
        db.flush()
        after = run_reconciliation(db, seller_id, as_of=date(2026, 11, 28))
        assert after.auto_resolved >= 1
        assert db.get(ExceptionRow, short.id).status == "resolved"  # type: ignore[union-attr]


def test_same_amount_deposits_each_used_once(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    build_shop(sid, "a@example.com")
    with seller_session(sid) as db:
        ch = db.scalars(select(Channel)).one()
        p1 = db.scalars(select(Payout)).one()
        p2 = Payout(seller_id=sid, channel_id=ch.id, external_id="PO2", paid_on=date(2026, 11, 21),
                    amount_centavos=p1.amount_centavos, destination="bank", reference="SHO2")
        db.add(p2)
        db.flush()
        db.add(MoneyEvent(seller_id=sid, channel_id=ch.id, payout_id=p2.id, type="adjustment",
                          amount_centavos=p1.amount_centavos, occurred_on=date(2026, 11, 21), external_key="adj"))
        for d in (date(2026, 11, 21), date(2026, 11, 22)):
            db.add(BankTransaction(seller_id=sid, account="bank", posted_on=d, amount_centavos=p1.amount_centavos,
                                   description="SHOPEE", external_key=f"dep-{d}"))
        db.flush()
        s = run_reconciliation(db, sid, as_of=date(2026, 11, 30))
        assert s.matched_deposits == 2
        kinds = [r.kind for r in db.scalars(select(ExceptionRow)).all()]
        assert "missing_deposit" not in kinds


def test_missing_deposit_flagged_after_window(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    build_shop(sid, "a@example.com")
    with seller_session(sid) as db:
        run_reconciliation(db, sid, as_of=date(2026, 11, 30))
        kinds = [r.kind for r in db.scalars(select(ExceptionRow)).all()]
        assert "missing_deposit" in kinds


def test_robust_z() -> None:
    assert robust_z([]) == []
    assert robust_z([5, 5, 5]) == [0.0, 0.0, 0.0]
    z = robust_z([10, 11, 9, 10, 10, 11, 9, 10, 40])
    assert z[-1] > 3.5 and abs(z[0]) < 1


def test_short_history_has_no_unusual_flags(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    build_shop(sid, "a@example.com")
    with seller_session(sid) as db:
        run_reconciliation(db, sid, as_of=date(2026, 11, 30))
        assert not db.scalars(select(ExceptionRow).where(ExceptionRow.kind == "unusual_payout")).all()


def test_resolve_api(client, db_url: str) -> None:  # type: ignore[no-untyped-def]
    reset_demo(7)
    client.post("/api/v1/auth/demo")
    h = {"X-CSRF-Token": client.cookies["kita_csrf"]}
    items = client.get("/api/v1/exceptions").json()
    assert items[0]["severity"] == "high"
    target = items[0]["id"]
    ok = client.post(f"/api/v1/exceptions/{target}/resolve", json={"status": "ignored", "note": "known"}, headers=h)
    assert ok.status_code == 200 and ok.json()["status"] == "ignored"
    again = client.post(f"/api/v1/exceptions/{target}/resolve", json={"status": "resolved"}, headers=h)
    assert again.status_code == 409
    import uuid

    assert client.post(f"/api/v1/exceptions/{uuid.uuid4()}/resolve", json={"status": "resolved"}, headers=h).status_code == 404
    payouts = client.get("/api/v1/payouts", params={"status": "issues"}).json()
    assert any(p["gap"] == 120_400 for p in payouts)
