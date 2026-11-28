"""Read an uploaded CSV or XLSX into headers and string cells, skipping title rows."""

import csv
import io
import re
from dataclasses import dataclass

_NUMERIC = re.compile(r"^[\s₱PHPphp()\-+.,\d]*$")


@dataclass(frozen=True)
class Table:
    headers: list[str]
    rows: list[list[str]]
    header_row: int


class UnreadableFile(ValueError):
    pass


def _cell(v: object) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.2f}"
    return str(v).strip()


def _grid(content: bytes, filename: str) -> list[list[str]]:
    if filename.lower().endswith((".xlsx", ".xlsm")):
        from openpyxl import load_workbook

        try:
            ws = load_workbook(io.BytesIO(content), read_only=True, data_only=True).active
        except Exception as exc:  # noqa: BLE001 - openpyxl raises many types
            raise UnreadableFile("couldn't open this Excel file") from exc
        if ws is None:
            raise UnreadableFile("the workbook has no sheets")
        return [[_cell(v) for v in row] for row in ws.iter_rows(values_only=True)]
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = content.decode("cp1252", errors="replace")
    return [[c.strip() for c in row] for row in csv.reader(io.StringIO(text))]


def find_header_row(grid: list[list[str]]) -> int:
    """First row with at least 4 filled cells, most of them not numbers or dates."""
    for i, row in enumerate(grid[:30]):
        filled = [c for c in row if c]
        if len(filled) >= 4 and sum(not _NUMERIC.match(c) for c in filled) / len(filled) >= 0.6:
            return i
    raise UnreadableFile("couldn't find a header row")


def read_table(content: bytes, filename: str) -> Table:
    grid = _grid(content, filename)
    h = find_header_row(grid)
    headers = [c.replace("﻿", "").strip() for c in grid[h]]
    while headers and not headers[-1]:
        headers.pop()
    width = len(headers)
    rows = [(r + [""] * width)[:width] for r in grid[h + 1 :] if any(c for c in r)]
    return Table(headers=headers, rows=rows, header_row=h)
