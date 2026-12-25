"""Read an uploaded CSV or XLSX into headers and string cells, skipping title rows."""

import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, time
from typing import Any

MAX_ROWS = 50_000
MAX_COLUMNS = 200
_NUMERIC = re.compile(r"^[\s₱PHPphp()\-+.,\d]*$")


@dataclass(frozen=True)
class Table:
    headers: list[str]
    rows: list[list[str]]
    header_row: int
    line_numbers: list[int] | None = None  # each row's line in the file, as a spreadsheet shows it


class UnreadableFile(ValueError):
    pass


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        if abs(v) >= 1e15:  # beyond this Excel has already lost digits: don't invent them
            return f"{v:.14E}"
        return str(int(v)) if v.is_integer() else f"{v:.2f}"
    if isinstance(v, datetime) and v.time() == time(0):
        return v.date().isoformat()
    return str(v).strip()


def _xlsx_grids(content: bytes) -> Iterator[list[list[str]]]:
    """Each sheet's cells, the one that was open when the file was saved first."""
    from openpyxl import load_workbook

    empty: list[str] = []
    try:
        wb: Any = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        sheets = [wb.active, *(ws for ws in wb.worksheets if ws is not wb.active)]
        for ws in sheets:
            if ws is None or not hasattr(ws, "reset_dimensions"):
                continue  # a chart sheet
            ws.reset_dimensions()  # some exporters write a wrong size, which would cut rows off
            grid: list[list[str]] = []
            filled = 0
            for row in ws.iter_rows(max_col=MAX_COLUMNS, values_only=True):
                cells = [_cell(v) for v in row]
                if not any(cells):
                    grid.append(empty)
                    continue
                filled += 1
                _check_size(filled)
                grid.append(cells)
            yield grid
    except UnreadableFile:
        raise
    except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
        raise UnreadableFile("couldn't open this Excel file") from exc


def _check_size(rows: int) -> None:
    if rows > MAX_ROWS + 30:
        raise UnreadableFile(f"this file has more than {MAX_ROWS:,} rows; export a shorter period")


def _text(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = content.decode("utf-16", errors="replace")
    else:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = content.decode("cp1252", errors="replace")
    return text.replace("\0", "")


def _split(text: str, delimiter: str) -> list[list[str]]:
    grid: list[list[str]] = []
    try:
        for row in csv.reader(io.StringIO(text, newline=None), delimiter=delimiter):
            grid.append([c.strip() for c in row[:MAX_COLUMNS]])
            _check_size(len(grid))
    except csv.Error as exc:
        raise UnreadableFile("couldn't read this CSV file") from exc
    return grid


def _delimiter(text: str) -> str:
    """The separator that gives the widest header row. Commas win a tie."""
    sample = "\n".join(text.splitlines()[:60])
    best, width = ",", 0
    for d in (",", ";", "\t"):
        try:
            grid = _split(sample, d)
            filled = sum(1 for c in grid[find_header_row(grid)] if c)
        except UnreadableFile:
            continue
        if filled > width:
            best, width = d, filled
    return best


def find_header_row(grid: list[list[str]]) -> int:
    """First row with at least 4 filled cells, most of them not numbers or dates."""
    for i, row in enumerate(grid[:30]):
        filled = [c for c in row if c]
        if len(filled) >= 4 and sum(not _NUMERIC.match(c) for c in filled) / len(filled) >= 0.6:
            return i
    raise UnreadableFile("couldn't find a header row")


def _unique(headers: list[str]) -> list[str]:
    """Two columns with one name must stay apart: the second becomes "Name (2)"."""
    out: list[str] = []
    for h in headers:
        name, n = h, 2
        while name and name in out:
            name, n = f"{h} ({n})", n + 1
        out.append(name)
    return out


def _table(grid: list[list[str]]) -> Table:
    h = find_header_row(grid)
    names = [c.replace("\ufeff", "").strip() for c in grid[h]]
    while names and not names[-1]:
        names.pop()
    width = len(names)
    rows: list[list[str]] = []
    lines: list[int] = []
    for i, r in enumerate(grid[h + 1 :], start=h + 2):
        row = (r + [""] * width)[:width]
        if any(r) and row != names:  # files joined together repeat their header
            rows.append(row)
            lines.append(i)
    return Table(headers=_unique(names), rows=rows, header_row=h, line_numbers=lines)


def read_table(content: bytes, filename: str) -> Table:
    if not filename.lower().endswith((".xlsx", ".xlsm")):
        text = _text(content)
        return _table(_split(text, _delimiter(text)))
    error = UnreadableFile("the workbook has no sheets")
    for grid in _xlsx_grids(content):
        try:
            return _table(grid)
        except UnreadableFile as exc:
            error = exc
    raise error
