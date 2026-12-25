from collections import Counter
from collections.abc import Callable
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from kita.db import seller_session
from kita.demo.reset import reset_demo
from kita.demo.types import GroundTruth
from kita.domain.anomaly import robust_z
from kita.domain.reconciliation import (
    check_payout_sums,
    find_duplicate_fees,
    find_missing_refunds,
    find_stuck_cod,
    match_deposits,
    run_reconciliation,
)
from kita.models import (
    BankTransaction,
    Channel,
    ExceptionRow,
    MoneyEvent,
    Order,
    Payout,
    PayoutDepositMatch,
)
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
    build_shop(sid, "a@example.com")  # one payout, sent on Nov 20
    with seller_session(sid) as db:
        for day, missing in [(None, False), (date(2026, 11, 10), False), (date(2026, 11, 28), True)]:
            if day:  # money out: the statement covers this day
                db.add(BankTransaction(seller_id=sid, account="bank", posted_on=day, amount_centavos=-100,
                                       description="RENT", external_key=str(day)))
                db.flush()
            run_reconciliation(db, sid, as_of=date(2026, 11, 30))
            kinds = [r.kind for r in db.scalars(select(ExceptionRow)).all()]
            assert ("missing_deposit" in kinds) is missing, day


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


def _payout(db: Session, ch: Channel, ext: str, day: date, amount: int, ref: str) -> Payout:
    p = Payout(seller_id=ch.seller_id, channel_id=ch.id, external_id=ext, paid_on=day, amount_centavos=amount,
               destination="bank", reference=ref)
    db.add(p)
    db.flush()
    return p


def _deposit(db: Session, sid: UUID, day: date, amount: int, words: str = "TRANSFER") -> BankTransaction:
    t = BankTransaction(seller_id=sid, account="bank", posted_on=day, amount_centavos=amount, description=words,
                        external_key=f"{day}:{amount}:{words}")
    db.add(t)
    db.flush()
    return t


def test_deposits_that_name_a_payout_go_to_it(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="shopee", display_name="Shopee")
        db.add(ch)
        db.flush()
        a = _payout(db, ch, "A", date(2026, 11, 2), 100_000, "SHO-0001")
        b = _payout(db, ch, "B", date(2026, 11, 3), 100_000, "SHO-0002")
        for_b = _deposit(db, sid, date(2026, 11, 4), 100_000, "SHOPEE SHO-0002")
        for_a = _deposit(db, sid, date(2026, 11, 12), 100_000, "SHOPEE SHO-0001")  # late, but named
        _payout(db, ch, "Z", date(2026, 11, 5), -5_000, "SHO-0003")  # owed to the platform
        _, drafts = match_deposits(db, date(2026, 11, 30))
        assert drafts == []
        assert dict(db.execute(select(PayoutDepositMatch.payout_id, PayoutDepositMatch.bank_txn_id)).all()) == {
            a.id: for_a.id, b.id: for_b.id}


def test_only_nearby_payouts_can_share_a_deposit(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="shopee", display_name="Shopee")
        db.add(ch)
        db.flush()
        _payout(db, ch, "A", date(2026, 9, 1), 60_000, "SHO-0001")
        _payout(db, ch, "B", date(2026, 11, 3), 40_000, "SHO-0002")
        _deposit(db, sid, date(2026, 11, 4), 100_000)
        assert match_deposits(db, date(2026, 11, 30))[0] == 0


def test_a_payout_without_its_payments_is_not_a_mismatch(client, make_seller: Callable[[str], UUID]) -> None:  # type: ignore[no-untyped-def]
    # PayMongo says how much it paid out, not which payments that covers.
    shop = build_shop(make_seller("A"), "a@example.com")
    with seller_session(shop.seller_id) as db:
        ch = Channel(seller_id=shop.seller_id, kind="paymongo", display_name="PayMongo")
        db.add(ch)
        db.flush()
        db.add(MoneyEvent(seller_id=shop.seller_id, channel_id=ch.id, type="sale", amount_centavos=100_000,
                          occurred_on=date(2026, 11, 5), external_key="pay_1:sale"))
        _payout(db, ch, "po_1", date(2026, 11, 7), 70_000, "PM-000001")
        assert check_payout_sums(db) == []
    client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "pass-1234"})
    rows = {p["external_id"]: p for p in client.get("/api/v1/payouts").json()}
    assert rows["po_1"]["gap"] == 0
    # What it paid is no longer owed, and nothing was owed before the month it was earned.
    owed = {c["display_name"]: c["amount"] for c in client.get("/api/v1/overview?month=2026-11").json()["owed_by_channel"]}
    assert owed["PayMongo"] == 30_000
    fc = client.get("/api/v1/forecast").json()
    paymongo = next(c for c in fc["channels"] if c["channel_name"] == "PayMongo")
    assert paymongo["weeks"][0]["p50"] - paymongo["weeks"][1]["p50"] == 30_000


def test_open_problems_are_kept_up_to_date(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    build_shop(sid, "a@example.com")
    as_of = date(2026, 11, 30)
    with seller_session(sid) as db:
        payout = db.scalars(select(Payout)).one()
        full = payout.amount_centavos

        def check(short: int) -> tuple[ExceptionRow, int]:
            payout.amount_centavos = full - short
            db.flush()
            s = run_reconciliation(db, sid, as_of=as_of)
            db.expire_all()
            return db.scalars(select(ExceptionRow).where(ExceptionRow.kind == "payout_mismatch")).one(), s.created

        row, created = check(1_000)
        assert (row.amount_centavos, created) == (1_000, 1)
        row, created = check(2_500)
        assert row.amount_centavos == 2_500 and "₱25.00 short" in row.title and "₱25.00" in (row.explanation or "")
        assert created == 0
        assert check(0)[0].status == "resolved"
        row, created = check(3_000)  # the same payout is short again
        assert (row.status, row.amount_centavos, row.resolved_at, created) == ("open", 3_000, None, 1)
        db.execute(update(ExceptionRow).values(status="ignored", resolved_at=datetime.now(UTC)))
        row, created = check(4_000)
        assert (row.status, row.amount_centavos, created) == ("ignored", 3_000, 0)  # the seller's word stands


def test_one_fee_per_item_is_not_a_duplicate(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    shop = build_shop(sid, "a@example.com")
    with seller_session(sid) as db:
        def add(key: str, type_: str, amount: int) -> None:
            db.add(MoneyEvent(seller_id=sid, channel_id=shop.channel_id, order_id=shop.order_ids[0], type=type_,
                              amount_centavos=amount, occurred_on=date(2026, 11, 9), external_key=key))
            db.flush()

        add("two", "commission", -1_500)  # another amount: another charge, not the same one twice
        assert find_duplicate_fees(db) == []
        add("item2", "sale", 50_000)
        add("item2-fee", "commission", -4_000)  # the second item's own commission
        assert find_duplicate_fees(db) == []
        add("again", "commission", -4_000)
        (dup,) = find_duplicate_fees(db)
        assert dup.amount_centavos == 4_000 and "3 times" in dup.title


def test_cod_and_returns_need_money_behind_them(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    shop = build_shop(sid, "a@example.com")
    with seller_session(sid) as db:
        third = db.get(Order, shop.order_ids[2])
        assert third is not None
        third.payment_method, third.completed_on = "cod", date(2026, 11, 1)
        db.flush()
        assert [d.amount_centavos for d in find_stuck_cod(db, date(2026, 11, 30))] == [40_500]
        db.add(MoneyEvent(seller_id=sid, channel_id=shop.channel_id, order_id=third.id, type="refund",
                          amount_centavos=-50_000, occurred_on=date(2026, 11, 30), external_key="r"))
        db.flush()
        assert find_stuck_cod(db, date(2026, 11, 30)) == []  # nothing is owed any more
        # A returned order from a source that sends no money lines (Shopify) proves nothing.
        db.add(Order(seller_id=sid, channel_id=shop.channel_id, external_id="WEB", placed_at=datetime(2026, 11, 1, tzinfo=UTC),
                     placed_on=date(2026, 11, 1), status="returned", payment_method="card", gross_centavos=1_000))
        db.flush()
        assert find_missing_refunds(db) == []


def test_old_problem_payouts_are_not_cut_off(client, make_seller: Callable[[str], UUID], monkeypatch) -> None:  # type: ignore[no-untyped-def]
    from kita.api import recon

    shop = build_shop(make_seller("A"), "a@example.com")
    with seller_session(shop.seller_id) as db:
        ch = db.get(Channel, shop.channel_id)
        assert ch is not None
        db.execute(update(Payout).values(amount_centavos=Payout.amount_centavos - 100))
        for n in range(5):
            _payout(db, ch, f"NEW{n}", date(2026, 12, 1), 100, f"SHO-10{n}")
    real = recon._payout_rows
    monkeypatch.setattr(recon, "_payout_rows", lambda db, where, limit=3: real(db, where, limit))
    client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "pass-1234"})
    assert len(client.get("/api/v1/payouts").json()) == 3
    assert [p["external_id"] for p in client.get("/api/v1/payouts?status=issues").json()] == ["PO1"]
