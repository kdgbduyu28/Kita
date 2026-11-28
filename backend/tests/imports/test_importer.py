from collections.abc import Callable
from datetime import date
from uuid import UUID

from sqlalchemy import func, select

from kita.db import seller_session
from kita.imports.importer import RowError, apply_import, parse_row
from kita.imports.read import Table
from kita.imports.schema import ColumnMapping, Mapping, TargetField
from kita.models import Channel, MoneyEvent, Order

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
