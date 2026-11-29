"""Seller-center settlement reports rendered from the ground truth, plus layout variants.

The layouts are modeled on the kind of columns sellers see, described in our own words. They are
not copies of real platform files.
"""

import csv
import io
import random
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Literal
from uuid import UUID

from kita.demo.types import GroundTruth
from kita.imports.schema import FIELD_EVENT_TYPE, TargetField
from kita.money import format_php

F = TargetField
AMOUNT_FIELDS = [f for f, t in FIELD_EVENT_TYPE.items() if t is not None] + [F.net]
DEDUCTIONS = {
    F.seller_voucher, F.commission, F.transaction_fee, F.service_fee, F.shipping_fee,
    F.return_shipping, F.refund, F.withholding_tax,
}
MoneyStyle = Literal["plain", "peso", "parens"]
Row = dict[TargetField, int | str | date]


@dataclass(frozen=True)
class Layout:
    headers: dict[TargetField, str]
    extra: list[str] = field(default_factory=list)
    negate: frozenset[TargetField] = frozenset()  # deductions shown as positive numbers
    date_format: str = "%Y-%m-%d"
    money_style: MoneyStyle = "plain"
    preamble: tuple[str, ...] = ()


BASE_LAYOUTS: dict[str, Layout] = {
    "shopee": Layout(
        headers={
            F.order_external_id: "Order ID", F.settled_on: "Payout Completed Date",
            F.gross: "Product Price", F.seller_voucher: "Seller Voucher",
            F.commission: "Commission Fee", F.transaction_fee: "Transaction Fee",
            F.shipping_fee: "Shipping Fee Paid by Seller", F.shipping_subsidy: "Shipping Rebate",
            F.return_shipping: "Return Shipping Fee", F.refund: "Refund Amount",
            F.withholding_tax: "Withholding Tax", F.net: "Total Released Amount",
        },
        extra=["Buyer Username", "Order Creation Date"],
    ),
    "lazada": Layout(
        headers={
            F.order_external_id: "Order Number", F.settled_on: "Statement Date",
            F.gross: "Item Price Credit", F.seller_voucher: "Voucher (Seller)",
            F.commission: "Commission", F.transaction_fee: "Payment Fee",
            F.shipping_fee: "Shipping Fee (Charged)", F.shipping_subsidy: "Shipping Fee Subsidy",
            F.return_shipping: "Reverse Shipping Fee", F.refund: "Refund",
            F.withholding_tax: "Withholding Tax", F.net: "Amount Released",
        },
        extra=["Seller SKU", "Customer Name"],
        negate=frozenset(DEDUCTIONS),
        date_format="%d %b %Y",
        money_style="peso",
        preamble=("Account Statement", "Seller: Lakbay Bags"),
    ),
    "tiktok": Layout(
        headers={
            F.order_external_id: "Order/adjustment ID", F.settled_on: "Settlement time",
            F.gross: "Subtotal before discounts", F.seller_voucher: "Seller discounts",
            F.commission: "Platform commission fee", F.transaction_fee: "Transaction fee",
            F.shipping_fee: "Shipping fee", F.shipping_subsidy: "Shipping fee subsidy",
            F.return_shipping: "Return shipping fee", F.refund: "Refund subtotal",
            F.withholding_tax: "Withholding tax", F.net: "Total settlement amount",
        },
        extra=["Recipient phone", "Type"],
        date_format="%Y/%m/%d",
    ),
}

# Renames used to make layout variants for the mapper eval (English, Filipino, abbreviations).
VARIANT_NAMES: dict[TargetField, list[str]] = {
    F.order_external_id: ["Order No.", "Order Number", "Order SN", "Numero ng Order", "Order Ref"],
    F.settled_on: ["Release Date", "Settled On", "Petsa ng Payout", "Payment Date", "Date Released"],
    F.gross: ["Item Subtotal", "Original Price", "Gross Sales", "Halaga ng Item", "Merchandise Subtotal"],
    F.seller_voucher: ["Shop Voucher", "Seller-funded Discount", "Diskwento ng Seller", "Voucher Sponsored by Seller"],
    F.commission: ["Marketplace Commission", "Komisyon", "Comm. Fee", "Commission Charge"],
    F.transaction_fee: ["Payment Processing Fee", "Txn Fee", "Bayad sa Transaksyon", "Card/E-wallet Fee"],
    F.service_fee: ["Program Fee", "Service Charge"],
    F.shipping_fee: ["Logistics Fee", "Shipping Charged", "Delivery Fee (Seller)", "Bayad sa Shipping"],
    F.shipping_subsidy: ["Shipping Discount", "Logistics Rebate", "Shipping Fee Rebate"],
    F.return_shipping: ["Reverse Logistics Fee", "Return Fee", "Bayad sa Pagbalik"],
    F.refund: ["Buyer Refund", "Refunded Amount", "Ibinalik na Bayad"],
    F.withholding_tax: ["WHT", "EWT (RR 16-2023)", "Tax Withheld", "Buwis na Kinaltas"],
    F.net: ["Net Payout", "Escrow Amount", "Final Amount", "Halagang Natanggap", "Settlement Amount"],
}
EXTRA_POOL = ["Buyer Name", "Contact Number", "Delivery Address", "Tracking No.", "Remarks", "Variation"]
DATE_FORMATS = ["%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d %b %Y", "%Y/%m/%d", "%b %d, %Y"]
_FAKE_PII = {"Buyer Name": "J. Dela Cruz", "Customer Name": "M. Santos", "Contact Number": "0917xxxxxxx",
             "Recipient phone": "0918xxxxxxx", "Delivery Address": "Brgy. Sample, Quezon City",
             "Buyer Username": "buyer_ph123"}


def settlement_rows(truth: GroundTruth, kind: str, month: date | None = None) -> list[Row]:
    """One row per (order, payout) for a channel; `net` is the order's total in that payout."""
    ch = next(c for c in truth.channels if c.kind == kind)
    payouts = {
        p.id: p for p in truth.payouts
        if p.channel_id == ch.id and (month is None or (p.paid_on.year, p.paid_on.month) == (month.year, month.month))
    }
    order_ext = {o.id: o.external_id for o in truth.orders}
    type_to_field = {t: f for f, t in FIELD_EVENT_TYPE.items() if t is not None}
    grouped: defaultdict[tuple[UUID, UUID], dict[TargetField, int]] = defaultdict(lambda: defaultdict(int))
    for e in truth.events:
        if e.payout_id in payouts and e.order_id:
            grouped[(e.order_id, e.payout_id)][type_to_field[e.type]] += e.amount_centavos  # type: ignore[index]
    rows: list[Row] = []
    for (order_id, payout_id), amounts in grouped.items():
        row: Row = {F.order_external_id: order_ext[order_id], F.settled_on: payouts[payout_id].paid_on}
        for f in AMOUNT_FIELDS:
            if f != F.net:
                row[f] = amounts.get(f, 0)
        row[F.net] = sum(amounts.values())
        rows.append(row)
    rows.sort(key=lambda r: (str(r[F.settled_on]), str(r[F.order_external_id])))
    return rows


def _money(v: int, style: MoneyStyle) -> str:
    if style == "peso":
        return format_php(v)
    if style == "parens" and v < 0:
        return f"({format_php(-v)[1:]})"
    sign = "-" if v < 0 else ""
    return f"{sign}{abs(v) // 100}.{abs(v) % 100:02d}"


def _cells(rows: list[Row], layout: Layout) -> tuple[list[str], list[list[str]]]:
    fields = list(layout.headers)
    headers = [layout.headers[f] for f in fields] + layout.extra
    out = []
    for r in rows:
        cells = []
        for f in fields:
            v = r[f]
            if isinstance(v, date):
                cells.append(v.strftime(layout.date_format))
            elif isinstance(v, int):
                cells.append(_money(-v if f in layout.negate else v, layout.money_style))
            else:
                cells.append(str(v))
        cells += [_FAKE_PII.get(x, "") for x in layout.extra]
        out.append(cells)
    return headers, out


def render(rows: list[Row], layout: Layout, fmt: Literal["csv", "xlsx"] = "csv") -> bytes:
    headers, body = _cells(rows, layout)
    if fmt == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        for line in layout.preamble:
            w.writerow([line])
        w.writerow(headers)
        w.writerows(body)
        return buf.getvalue().encode("utf-8-sig")
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    for line in layout.preamble:
        ws.append([line])
    ws.append(headers)
    for row in body:
        ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def variant(base: Layout, rng: random.Random, rows: list[Row]) -> tuple[Layout, dict[TargetField, str | None]]:
    """A plausible new layout of the same report, and its ground-truth mapping."""
    always_zero = {f for f in AMOUNT_FIELDS if f != F.net and all(r.get(f, 0) == 0 for r in rows)}
    headers: dict[TargetField, str] = {}
    for f, h in base.headers.items():
        if f in always_zero and rng.random() < 0.4:
            continue  # columns that are empty in this file are sometimes left out
        headers[f] = rng.choice(VARIANT_NAMES[f]) if rng.random() < 0.7 else h
    if F.service_fee not in headers and rng.random() < 0.2:
        headers[F.service_fee] = rng.choice(VARIANT_NAMES[F.service_fee])
    order = list(headers)
    head, tail = order[:2], order[2:]
    rng.shuffle(tail)
    if rng.random() < 0.3:
        head.reverse()
    ordered = {f: headers[f] for f in head + tail}
    negate = frozenset(f for f in DEDUCTIONS if f in ordered and rng.random() < 0.4)
    extras = rng.sample(EXTRA_POOL, rng.randint(1, 3))
    layout = Layout(
        headers=ordered,
        extra=extras,
        negate=negate,
        date_format=rng.choice(DATE_FORMATS),
        money_style=rng.choice(["plain", "peso", "parens"]),
        preamble=tuple(["Settlement report", "Generated for Lakbay Bags"][: rng.randint(0, 2)]),
    )
    truth_map: dict[TargetField, str | None] = {f: ordered.get(f) for f in TargetField}
    return layout, truth_map


def sample_reports(truth: GroundTruth) -> dict[str, bytes]:
    """The files offered as "Try a sample file" in the demo."""
    nov = date(2026, 11, 1)
    files = {
        "shopee-income-nov-2026.csv": render(settlement_rows(truth, "shopee", nov), BASE_LAYOUTS["shopee"]),
        "lazada-statement-nov-2026.xlsx": render(settlement_rows(truth, "lazada", nov), BASE_LAYOUTS["lazada"], "xlsx"),
        "tiktok-settlement-nov-2026.csv": render(settlement_rows(truth, "tiktok", nov), BASE_LAYOUTS["tiktok"]),
    }
    shopee_rows = settlement_rows(truth, "shopee", nov)
    new_layout, _ = variant(BASE_LAYOUTS["shopee"], random.Random(2026), shopee_rows)
    files["shopee-income-new-layout.csv"] = render(shopee_rows, replace(new_layout, preamble=()))
    return files
