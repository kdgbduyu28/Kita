"""Map columns with a keyword dictionary and fuzzy matching. No model involved."""

from contextlib import suppress
from datetime import date, datetime

from rapidfuzz import fuzz

from kita.imports.fingerprint import normalize_header
from kita.imports.read import Table
from kita.imports.schema import ColumnMapping, Mapping, TargetField
from kita.money import parse_php

F = TargetField
KEYWORDS: dict[TargetField, list[str]] = {
    F.order_external_id: [
        "order id", "order number", "order no", "order sn", "order/adjustment id",
    ],
    F.settled_on: ["payout completed date", "statement date", "settlement time", "settlement date",
                   "release date", "payout date"],
    F.gross: ["product price", "item price credit", "subtotal before discounts", "item price",
              "gross"],
    F.seller_voucher: ["seller voucher", "voucher (seller)", "seller discounts", "seller discount"],
    F.commission: ["commission fee", "commission", "platform commission fee"],
    F.transaction_fee: ["transaction fee", "payment fee"],
    F.service_fee: ["service fee"],
    F.shipping_fee: ["shipping fee paid by seller", "shipping fee (charged)", "shipping fee"],
    F.shipping_subsidy: ["shipping rebate", "shipping fee subsidy", "shipping subsidy"],
    F.return_shipping: ["return shipping fee", "reverse shipping fee"],
    F.refund: ["refund amount", "refund", "refund subtotal"],
    F.withholding_tax: ["withholding tax"],
    F.net: ["total released amount", "amount released", "total settlement amount", "net amount"],
}
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%Y/%m/%d", "%b %d, %Y",
                "%d-%m-%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y/%m/%d %H:%M:%S",
                "%Y/%m/%d %H:%M", "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S",
                "%m/%d/%Y %H:%M", "%m-%d-%Y", "%d %b %Y %H:%M:%S", "%d %b %Y %H:%M", "%d %B %Y",
                "%B %d, %Y"]
DEDUCTION_FIELDS = {F.seller_voucher, F.commission, F.transaction_fee, F.service_fee,
                    F.shipping_fee, F.return_shipping, F.refund, F.withholding_tax}


def _score(field: TargetField, header: str) -> float:
    h = normalize_header(header)
    best = 0.0
    for kw in KEYWORDS[field]:
        s = 100.0 if h == kw else fuzz.token_set_ratio(h, kw) * (0.95 if kw in h else 0.85)
        best = max(best, s)
    return best / 100


def _dates(samples: set[str], fmt: str) -> list[date]:
    out = []
    for s in samples:
        with suppress(ValueError):
            out.append(datetime.strptime(s, fmt).date())
    return out


def _span(days: list[date]) -> int:
    return (max(days) - min(days)).days


def guess_date_format(values: list[str]) -> tuple[str | None, bool]:
    """The format that reads the date column, and whether day and month could be swapped.

    11/05/2026 is 11 May or November 5. The whole column decides: a 13 can't be a month, and one
    report covers a short period, so the reading with the shorter span wins.
    """
    samples = {s for s in values if s}
    best: str | None = None
    dates: list[date] = []
    for fmt in DATE_FORMATS:
        read = _dates(samples, fmt)
        if len(read) > len(dates):
            best, dates = fmt, read
    # A footer or two in the column is fine; a format that misses most of it isn't.
    if best is None or len(dates) * 2 <= len(samples):
        return None, False
    if not best.startswith(("%d/%m", "%d-%m")):
        return best, False
    swapped = best.replace("%d", "?").replace("%m", "%d").replace("?", "%m")
    other = _dates(samples, swapped)
    if len(other) < len(dates) or other == dates:
        return best, False
    if _span(other) == _span(dates):
        return best, True
    return (swapped if _span(other) < _span(dates) else best), False


def infer_negate(field: TargetField, samples: list[str]) -> bool:
    """A deduction shown mostly as positive numbers is negated on import."""
    if field not in DEDUCTION_FIELDS:
        return False
    values = []
    for s in samples:
        try:
            v = parse_php(s)
        except ValueError:
            continue
        if v:
            values.append(v)
    return bool(values) and sum(v > 0 for v in values) > len(values) / 2


def doubt(column: ColumnMapping) -> ColumnMapping:
    """Ask the seller to look at a column even though its name is a good match."""
    return column.model_copy(update={"confidence": min(column.confidence, 0.5)})


def rules_mapping(table: Table) -> Mapping:
    cols = list(range(len(table.headers)))
    samples = {i: [r[i] for r in table.rows[:50]] for i in cols}
    # Greedy assignment: best (field, column) pairs first, each column used once.
    pairs = sorted(
        ((_score(f, table.headers[i]), f, i) for f in TargetField for i in cols),
        key=lambda t: -t[0],
    )
    taken_f: dict[TargetField, tuple[float, int]] = {}
    taken_c: set[int] = set()
    for score, f, i in pairs:
        if score < 0.6 or f in taken_f or i in taken_c:
            continue
        taken_f[f] = (score, i)
        taken_c.add(i)
    columns = []
    for f in TargetField:
        if f in taken_f:
            score, i = taken_f[f]
            columns.append(ColumnMapping(field=f, source=table.headers[i],
                                         negate=infer_negate(f, samples[i]),
                                         confidence=round(score, 3)))
        else:
            columns.append(ColumnMapping(field=f, source=None, negate=False, confidence=0.0))
    date_col = taken_f.get(F.settled_on)
    fmt, unsure = guess_date_format([r[date_col[1]] for r in table.rows] if date_col else [])
    if unsure or fmt is None:
        columns = [doubt(c) if c.field == F.settled_on else c for c in columns]
    return Mapping(columns=columns, date_format=fmt or "%Y-%m-%d", header_row=table.header_row,
                   method="rules")
