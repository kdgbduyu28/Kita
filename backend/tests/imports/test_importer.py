from collections.abc import Callable
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.db import seller_session
from kita.imports.importer import ImportResult, RowError, apply_import, parse_row
from kita.imports.read import Table
from kita.imports.schema import ColumnMapping, Mapping, TargetField
from kita.models import Channel, ColumnMappingRow, MoneyEvent, Order

F = TargetField
HEADERS = ["Order", "Date", "Price", "Commission", "Withholding", "Net"]


def _mapping(negate_commission: bool = False) -> Mapping:
    src = {F.order_external_id: "Order", F.settled_on: "Date", F.gross: "Price",
           F.commission: "Commission", F.withholding_tax: "Withholding", F.net: "Net"}
    return Mapping(columns=[ColumnMapping(field=f, source=src.get(f), negate=(f == F.commission and negate_commission), confidence=1.0) for f in F], date_format="%Y-%m-%d")


def test_parse_row_mixed_money_formats() -> None:
    p = parse_row(["A1", "2026-11-02", "₱1,000.00", "(80.00)", "-5", "915.00"], HEADERS, _mapping())
    assert p.amounts[F.gross] == 100_000 and p.amounts[F.commission] == -8_000 and p.amounts[F.withholding_tax] == -500
    assert p.net == 91_500 and p.settled_on == date(2026, 11, 2)


def test_parse_row_negate_and_blank_optional() -> None:
    p = parse_row(["A1", "2026-11-02", "1000", "80", "", "920"], HEADERS, _mapping(negate_commission=True))
    assert p.amounts[F.commission] == -8_000 and F.withholding_tax not in p.amounts


def test_parse_row_rejects_mismatch_and_bad_date() -> None:
    for cells, msg in [
        (["A1", "2026-11-02", "1000", "-80", "0", "999"], "add up to"),
        (["A1", "02/11/2026", "1000", "-80", "0", "920"], "doesn't match"),
        (["A1", "2026-11-02", "", "-80", "0", "920"], "missing gross"),
    ]:
        try:
            parse_row(cells, HEADERS, _mapping())
        except RowError as exc:
            assert msg in str(exc)
        else:
            raise AssertionError(cells)


def test_apply_import_is_idempotent_and_rejects_bad_rows(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    table = Table(HEADERS, [
        ["A1", "2026-11-02", "1000.00", "-80.00", "-5.00", "915.00"],
        ["A2", "2026-11-02", "500.00", "-40.00", "0", "999.00"],  # doesn't add up
    ], 0)
    with seller_session(sid) as db:
        ch = Channel(seller_id=sid, kind="shopee", display_name="Shopee")
        db.add(ch)
        db.flush()
        first = apply_import(db, sid, ch, table, _mapping())
        again = apply_import(db, sid, ch, table, _mapping())
        assert (first.rows_ok, len(first.rejected), first.imported_events) == (1, 1, 3)
        assert (again.imported_events, again.already_present) == (0, 3)
        assert db.scalar(select(func.count()).select_from(MoneyEvent)) == 3
        assert db.scalar(select(func.count()).select_from(Order)) == 1
        assert first.rejected[0]["row"] == 3


def _shop(db: Session, sid: UUID) -> Channel:
    ch = Channel(seller_id=sid, kind="shopee", display_name="Shopee")
    db.add(ch)
    db.flush()
    return ch


def _run(db: Session, ch: Channel, *rows: list[str]) -> ImportResult:
    return apply_import(db, ch.seller_id, ch, Table(HEADERS, list(rows), 0), _mapping())


def _total(db: Session) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(MoneyEvent.amount_centavos), 0))) or 0)


SALE = ["A1", "2026-11-02", "1000.00", "-80.00", "0", "920.00"]


def test_every_row_of_an_order_counts(make_seller: Callable[[str], UUID]) -> None:
    # Two items settled together, then one taken back the week after: three rows, one order.
    rows = [SALE, ["A1", "2026-11-02", "500.00", "-40.00", "0", "460.00"],
            ["A1", "2026-11-09", "-500.00", "40.00", "0", "-460.00"]]
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        first = _run(db, ch, *rows)
        assert (first.rows_ok, first.rejected, first.imported_events) == (3, [], 4)
        assert _total(db) == 92_000
        order = db.scalars(select(Order)).one()
        assert order.gross_centavos == 100_000 and order.placed_on == date(2026, 11, 2)
        again = _run(db, ch, *rows)
        assert (again.imported_events, again.already_present, _total(db)) == (0, 4, 92_000)


def test_overlapping_reports_add_only_what_is_new(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    later = ["A1", "2026-11-20", "250.00", "-20.00", "0", "230.00"]
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _run(db, ch, SALE)
        second = _run(db, ch, SALE, later)
        assert (second.imported_events, second.already_present, second.rejected) == (2, 2, [])
        db.expire_all()
        assert _total(db) == 115_000 and db.scalars(select(Order)).one().gross_centavos == 125_000


def test_rows_that_conflict_with_the_ledger_are_shown(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _run(db, ch, SALE)
        changed = _run(db, ch, ["A1", "2026-11-02", "900.00", "-80.00", "0", "820.00"])
        assert changed.rows_ok == 0 and "different sale: ₱1,000.00" in changed.rejected[0]["reason"]
        redated = _run(db, ch, ["A1", "2026-11-05", *SALE[2:]])
        assert redated.rows_ok == 0 and "2026-11-02" in redated.rejected[0]["reason"]
        assert _total(db) == 92_000


def test_an_exact_copy_of_a_row_counts_once(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        r = _run(db, _shop(db, sid), SALE, SALE)
        assert (r.rows_ok, _total(db)) == (1, 92_000)
        assert r.rejected == [{"row": 3, "order": "A1", "reason": "an exact copy of row 2, so it was counted once"}]


def test_events_no_report_brought_in_are_matched_whatever_their_date(make_seller: Callable[[str], UUID]) -> None:
    # The demo ledger dates events by order; its reports date them by payout.
    from tests.factories import build_shop

    shop = build_shop(make_seller("A"), "a@example.com")
    with seller_session(shop.seller_id) as db:
        ch = db.get(Channel, shop.channel_id)
        assert ch is not None
        before = _total(db)
        # SH-3 is a ₱500 sale with no commission yet.
        r = _run(db, ch, ["SH-3", "2026-12-05", "500.00", "-40.00", "0", "460.00"])
        assert (r.imported_events, r.already_present, _total(db)) == (1, 1, before - 4_000)
        again = _run(db, ch, ["SH-3", "2026-12-05", "500.00", "-40.00", "0", "460.00"])
        assert (again.imported_events, again.rejected) == (0, [])


def test_a_mapping_that_reads_nothing_is_not_remembered(make_seller: Callable[[str], UUID]) -> None:
    sid = make_seller("A")
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        _run(db, ch, ["A1", "2026-11-02", "1000.00", "-80.00", "0", "1.00"])
        assert db.scalar(select(func.count()).select_from(ColumnMappingRow)) == 0
        _run(db, ch, SALE)
        assert db.scalar(select(func.count()).select_from(ColumnMappingRow)) == 1


@pytest.mark.parametrize("order", ["5.78123E+17", "5.78000000000000E+17", "x" * 121])
def test_damaged_order_numbers_are_rejected(order: str) -> None:
    with pytest.raises(RowError, match="order number"):
        parse_row([order, *SALE[1:]], HEADERS, _mapping())


@pytest.mark.parametrize("order", ["'576000123456789012", '="576000123456789012"', "576000123456789012"])
def test_protected_order_numbers_are_unwrapped(order: str) -> None:
    assert parse_row([order, *SALE[1:]], HEADERS, _mapping()).order_external_id == "576000123456789012"


def test_dates_from_excel_cells_and_with_offsets() -> None:
    m = _mapping().model_copy(update={"date_format": "%d %b %Y"})
    for text, day in [("02 Nov 2026", 2), ("2026-11-02", 2), ("2026-11-02 23:30:00", 2),
                      ("2026-11-01T18:00:00+00:00", 2)]:  # 2 AM on the 2nd in Manila
        assert parse_row(["A1", text, *SALE[2:]], HEADERS, m).settled_on == date(2026, 11, day), text
    with pytest.raises(RowError, match="year"):
        parse_row(["A1", "02 Nov 0226", *SALE[2:]], HEADERS, m)


def test_a_dash_means_zero() -> None:
    p = parse_row(["A1", "2026-11-02", "1000", "-", "–", "1000"], HEADERS, _mapping())
    assert p.amounts[F.commission] == 0 and p.net == 100_000


def _respell(db: Session, order: str, spelled: str) -> None:
    """Give an order the number an older import would have kept for it."""
    o = db.scalars(select(Order).where(Order.external_id == order)).one()
    for e in db.scalars(select(MoneyEvent).where(MoneyEvent.order_id == o.id)):
        e.external_key = e.external_key.replace(order, spelled, 1)
    o.external_id = spelled
    db.flush()


@pytest.mark.parametrize("spelled", ["'5781", '="5781"', "5781.00"])
def test_an_order_an_older_import_spelled_differently_is_not_counted_twice(
    make_seller: Callable[[str], UUID], spelled: str
) -> None:
    sid = make_seller("A")
    sale = ["5781", "2026-11-02", "1000", "-80", "0", "920"]
    refund = ["5781", "2026-11-09", "-200", "16", "0", "-184"]
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        apply_import(db, sid, ch, Table(HEADERS, [sale], 0), _mapping())
        _respell(db, "5781", spelled)
        result = apply_import(db, sid, ch, Table(HEADERS, [sale, refund], 0), _mapping())
        assert (result.imported_events, result.already_present, result.rejected) == (2, 2, [])
        assert db.scalar(select(func.sum(MoneyEvent.amount_centavos))) == 73_600
        assert db.scalars(select(Order.external_id)).all() == [spelled]


def test_an_order_already_under_two_numbers_is_rejected_with_the_reason(
    make_seller: Callable[[str], UUID]
) -> None:
    sid = make_seller("A")
    row = ["5781", "2026-11-02", "1000", "-80", "0", "920"]
    with seller_session(sid) as db:
        ch = _shop(db, sid)
        apply_import(db, sid, ch, Table(HEADERS, [row], 0), _mapping())
        _respell(db, "5781", "'5781")
        db.add(Order(
            seller_id=sid, channel_id=ch.id, external_id="5781",
            placed_at=datetime(2026, 11, 2, 4, tzinfo=UTC), placed_on=date(2026, 11, 2),
            status="completed", payment_method="ewallet", gross_centavos=100_000,
            platform_voucher_centavos=0))
        db.flush()
        result = apply_import(db, sid, ch, Table(HEADERS, [row], 0), _mapping())
        assert (result.rows_ok, result.imported_events) == (0, 0)
        assert "under two numbers" in result.rejected[0]["reason"]
