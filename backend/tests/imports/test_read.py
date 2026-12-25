"""Files as sellers really have them: Excel, other separators, joined and damaged exports."""

import io
from datetime import datetime

import pytest
from openpyxl import Workbook

from kita.imports import read
from kita.imports.read import UnreadableFile, read_table

HEADERS = ["Order ID", "Payout Date", "Product Price", "Net Amount"]


def xlsx(*rows: list[object], first_sheet: str | None = None) -> bytes:
    wb = Workbook()
    if first_sheet:
        wb.active.append([first_sheet])
        ws = wb.create_sheet("Data")
    else:
        ws = wb.active
    for r in rows:
        ws.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_excel_numbers_and_dates() -> None:
    t = read_table(xlsx(HEADERS, [576000123456789012.0, datetime(2026, 11, 2), 1000.0, 915.5],
                        [576000123, datetime(2026, 11, 2, 14, 30), 1000, 915]), "x.xlsx")
    # A long number stored as a number has lost digits: it stays visibly shortened.
    assert t.rows[0][0].startswith("5.76000123456789") and t.rows[0][0].endswith("E+17")
    assert t.rows[0][1:] == ["2026-11-02", "1000", "915.50"]
    assert t.rows[1] == ["576000123", "2026-11-02 14:30:00", "1000", "915"]


def test_the_data_can_be_on_another_sheet() -> None:
    t = read_table(xlsx(HEADERS, ["A1", "2026-11-02", "10", "10"], first_sheet="Read me"), "x.xlsx")
    assert t.headers == HEADERS and len(t.rows) == 1


def test_broken_workbook_is_unreadable() -> None:
    with pytest.raises(UnreadableFile, match="Excel"):
        read_table(b"not a zip", "x.xlsx")


@pytest.mark.parametrize("separator", [",", ";", "\t"])
@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_separators_and_encodings(separator: str, encoding: str) -> None:
    lines = [HEADERS, ["A1", "2026-11-02", '"1,000.00"', "915.00"]]
    text = "\r\n".join(separator.join(r) for r in lines)
    t = read_table(text.encode(encoding), "x.csv")
    assert t.headers == HEADERS and t.rows == [["A1", "2026-11-02", "1,000.00", "915.00"]]


def test_repeated_headers_are_skipped_and_line_numbers_kept() -> None:
    head = ",".join(HEADERS)
    t = read_table(f"{head}\nA1,2026-11-02,1,1\n\n{head}\nA2,2026-11-02,2,2\n".encode(), "x.csv")
    assert [r[0] for r in t.rows] == ["A1", "A2"] and t.line_numbers == [2, 5]


def test_columns_with_one_name_stay_apart() -> None:
    t = read_table(b"Order ID,Date,Fee,Fee,Net\nA1,2026-11-02,1,2,3\n", "x.csv")
    assert t.headers == ["Order ID", "Date", "Fee", "Fee (2)", "Net"]


def test_too_many_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(read, "MAX_ROWS", 5)
    body = "\n".join(f"A{i},2026-11-02,1,1" for i in range(50))
    with pytest.raises(UnreadableFile, match="shorter period"):
        read_table(f"{','.join(HEADERS)}\n{body}".encode(), "x.csv")
