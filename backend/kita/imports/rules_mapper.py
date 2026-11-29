"""Map columns with a keyword dictionary and fuzzy matching. No model involved."""

from datetime import datetime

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
                "%d-%m-%Y", "%Y-%m-%d %H:%M:%S"]
DEDUCTION_FIELDS = {F.seller_voucher, F.commission, F.transaction_fee, F.service_fee,
                    F.shipping_fee, F.return_shipping, F.refund, F.withholding_tax}


def _score(field: TargetField, header: str) -> float:
    h = normalize_header(header)
    best = 0.0
    for kw in KEYWORDS[field]:
        s = 100.0 if h == kw else fuzz.token_set_ratio(h, kw) * (0.95 if kw in h else 0.85)
        best = max(best, s)
    return best / 100


def infer_date_format(samples: list[str]) -> str | None:
    samples = [s for s in samples if s][:20]
    for fmt in DATE_FORMATS:
        try:
            for s in samples:
                datetime.strptime(s, fmt)
            return fmt if samples else None
        except ValueError:
            continue
    return None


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
    fmt = infer_date_format(samples[date_col[1]]) if date_col else None
    return Mapping(columns=columns, date_format=fmt or "%Y-%m-%d", header_row=table.header_row,
                   method="rules")
