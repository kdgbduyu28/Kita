"""The copilot's read-only tools. Each returns text for the model plus the refs it may cite."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from kita.copilot.sql_guard import UnsafeSQL, run_readonly
from kita.domain.overview import month_overview
from kita.domain.reconciliation import ledger_as_of
from kita.domain.withholding import withholding_summary
from kita.models import (
    Channel,
    ExceptionRow,
    Listing,
    ListingProductMatch,
    MoneyEvent,
    Payout,
    Product,
)
from kita.money import format_php
from kita.rag.search import search
from kita.timeutil import manila_today

MAX_EXCEPTIONS = 50


@dataclass
class ToolResult:
    text: str
    # ref → label, e.g. payout:<id> → "LAZADA-PO-00012"
    refs: dict[str, str] = field(default_factory=dict)
    ok: bool = True


SCHEMA_HELP = (
    "Views (amounts are integer centavos; ₱1.00 = 100): channels(id, kind, display_name), "
    "orders(id, channel_id, external_id, placed_on, delivered_on, completed_on, status, "
    "payment_method, gross_centavos), order_lines(order_id, listing_id, qty, unit_price_centavos), "
    "listings(id, channel_id, title, sku, price_centavos), money_events(id, channel_id, order_id, "
    "payout_id, type, amount_centavos, occurred_on) where type is one of sale, seller_voucher, "
    "commission, transaction_fee, service_fee, shipping_fee_charged, shipping_subsidy, "
    "return_shipping, refund, withholding_tax, adjustment (deductions are negative), "
    "payouts(id, channel_id, external_id, paid_on, amount_centavos, destination, reference), "
    "bank_transactions(id, account, posted_on, amount_centavos, description), "
    "exceptions(id, kind, severity, status, title, amount_centavos, channel_id, detected_on), "
    "tax_withholding(channel_id, year, quarter, withheld_centavos). Name every money column you "
    "compute so that it ends in _centavos; it is then shown in pesos too."
)


def _money_cols(columns: list[str], rows: list[list[Any]]) -> list[list[Any]]:
    """Show centavo columns as pesos too, so the model never has to divide."""
    idx = [i for i, c in enumerate(columns) if c.endswith("centavos") or c in ("amount", "total")]
    out = []
    for r in rows:
        r2 = list(r)
        for i in idx:
            if isinstance(r2[i], int | float) and not isinstance(r2[i], bool):
                # An average can end in a fraction of a centavo.
                whole = int(Decimal(str(r2[i])).quantize(Decimal(1), rounding=ROUND_HALF_UP))
                r2[i] = f"{whole} ({format_php(whole)})"
        out.append(r2)
    return out


def query_ledger(db: Session, sql: str) -> ToolResult:
    try:
        res = run_readonly(db, sql)
    except UnsafeSQL as exc:
        return ToolResult(f"Query refused: {exc}. {SCHEMA_HELP}", ok=False)
    rows = _money_cols(res.columns, res.rows)
    body = json.dumps({"columns": res.columns, "rows": rows[:60]}, ensure_ascii=False, default=str)
    note = " (first 60 rows shown)" if len(rows) > 60 or res.truncated else ""
    refs: dict[str, str] = {}
    if "id" in res.columns and "external_id" in res.columns:
        i, j = res.columns.index("id"), res.columns.index("external_id")
        kind = "payout" if "paid_on" in res.columns else "order"
        refs = {f"{kind}:{r[i]}": str(r[j]) for r in res.rows[:60]}
    return ToolResult(f"{len(res.rows)} rows{note}: {body}", refs)


def payout_breakdown(db: Session, ref: str) -> ToolResult:
    p = db.scalar(select(Payout).where(Payout.external_id == ref.strip()))
    if p is None:
        p = db.scalar(select(Payout).where(Payout.reference == ref.strip()))
    if p is None:
        return ToolResult(f"No payout with reference {ref!r}.", ok=False)
    channel = db.get(Channel, p.channel_id)
    lines = db.execute(
        select(MoneyEvent.type, func.sum(MoneyEvent.amount_centavos), func.count())
        .where(MoneyEvent.payout_id == p.id).group_by(MoneyEvent.type)
    ).all()
    total = sum(int(v) for _, v, _ in lines)
    orders = db.scalar(select(func.count(func.distinct(MoneyEvent.order_id)))
                       .where(MoneyEvent.payout_id == p.id))
    prev = db.scalar(
        select(Payout).where(Payout.channel_id == p.channel_id, Payout.paid_on < p.paid_on)
        .order_by(Payout.paid_on.desc()).limit(1)
    )
    text = [f"Payout {p.external_id} from {channel.display_name if channel else '?'} paid on "
            f"{p.paid_on}: {format_php(p.amount_centavos)} for {orders} orders.",
            "Breakdown: " + "; ".join(f"{t} {format_php(int(v))} ({n} lines)" for t, v, n in lines),
            f"Breakdown total {format_php(total)}; gap {format_php(total - p.amount_centavos)}."]
    refs = {f"payout:{p.id}": p.external_id}
    if prev:
        prev_lines = dict(db.execute(
            select(MoneyEvent.type, func.sum(MoneyEvent.amount_centavos))
            .where(MoneyEvent.payout_id == prev.id).group_by(MoneyEvent.type)
        ).all())
        diffs = []
        now = {t: int(v) for t, v, _ in lines}
        for t in [*now, *(t for t in prev_lines if t not in now)]:
            d = now.get(t, 0) - int(prev_lines.get(t, 0))
            if d:
                diffs.append(f"{t} {'+' if d > 0 else ''}{format_php(d)}")
        text.append(f"Previous payout {prev.external_id} on {prev.paid_on}: "
                    f"{format_php(prev.amount_centavos)}; change by type: " + "; ".join(diffs))
        refs[f"payout:{prev.id}"] = prev.external_id
    return ToolResult("\n".join(text), refs)


def open_exceptions(db: Session) -> ToolResult:
    severity = case({"high": 0, "medium": 1}, value=ExceptionRow.severity, else_=2)
    is_open = ExceptionRow.status == "open"
    rows = db.scalars(
        select(ExceptionRow).where(is_open)
        .order_by(severity, func.abs(ExceptionRow.amount_centavos).desc(), ExceptionRow.id)
        .limit(MAX_EXCEPTIONS)
    ).all()
    if not rows:
        return ToolResult("No open exceptions.")
    total = db.scalar(select(func.count()).select_from(ExceptionRow).where(is_open)) or 0
    shown = f", the first {len(rows)} shown" if total > len(rows) else ""
    return ToolResult(
        f"{total} open problems{shown}, most serious first:\n" + "\n".join(
            f"- [{e.severity}] {e.title}"
            + (f", amount {format_php(e.amount_centavos)}" if e.amount_centavos else "")
            + f" (exception:{e.id})" for e in rows),
        {f"exception:{e.id}": e.title for e in rows},
    )


def pending_matches(db: Session) -> ToolResult:
    rows = db.execute(
        select(ListingProductMatch, Listing.title, Channel.display_name, Product.name)
        .join(Listing, Listing.id == ListingProductMatch.listing_id)
        .join(Channel, Channel.id == Listing.channel_id)
        .outerjoin(Product, Product.id == ListingProductMatch.product_id)
        .where(ListingProductMatch.status == "proposed")
        .order_by(ListingProductMatch.confidence.desc()).limit(20)
    ).all()
    if not rows:
        return ToolResult("No listing matches are waiting for review.")
    lines, refs = [], {}
    for m, title, channel, product in rows:
        cands = "; ".join(f"{c.get('name')} (product_id {c.get('product_id')})"
                          for c in (m.candidates or [])[:3])
        lines.append(f"- match:{m.id} {channel} listing \"{title}\" → "
                     f"{product or 'no product'} (product_id {m.product_id}), confidence "
                     f"{m.confidence:.2f}, {m.method}. Other candidates: {cands or 'none'}")
        refs[f"match:{m.id}"] = f"{channel}: {title}"
    return ToolResult("\n".join(lines), refs)


def month_summary(db: Session, month: str) -> ToolResult:
    try:
        first = date(int(month[:4]), int(month[5:7]), 1)
    except (ValueError, IndexError):
        return ToolResult("month must look like YYYY-MM", ok=False)
    o = month_overview(db, first)
    parts = {k: getattr(o, k) for k in ("gross_sales", "seller_vouchers", "commission", "fees",
                                         "shipping", "refunds", "withholding", "other", "net",
                                         "received")}
    owed = "; ".join(f"{c.display_name} {format_php(c.amount)}" for c in o.owed_by_channel)
    return ToolResult(f"{o.month}: " + "; ".join(f"{k} {format_php(v)}" for k, v in parts.items())
                      + (f". Still owed: {owed}" if owed else ""))


def withholding_status(db: Session) -> ToolResult:
    as_of = ledger_as_of(db) or manila_today()
    rows = withholding_summary(db, as_of)
    def cert(r: object) -> str:
        v = getattr(r, "certificate_withheld", None)
        return format_php(v) if v is not None else "none"

    return ToolResult("\n".join(
        f"- {r.channel_name} {r.period}: withheld {format_php(r.ledger_withheld)}, "
        f"2307 {cert(r)}, status {r.status}" for r in rows) or "No withholding yet.")


def search_rules(db: Session, query: str) -> ToolResult:
    passages = search(db, query, k=4)
    if not passages:
        return ToolResult("No guide covers this.", ok=False)
    return ToolResult(
        "\n\n".join(f"[{p.ref}] {p.title} — {p.heading}\n{p.text}" for p in passages),
        {p.ref: f"{p.title}: {p.heading}" for p in passages},
    )


TOOLS: dict[str, tuple[str, Callable[..., ToolResult]]] = {
    "query_ledger": ("Run one read-only SQL SELECT. Args: {sql}. " + SCHEMA_HELP, query_ledger),
    "payout_breakdown": ("A payout's lines by type and the change from the previous payout. "
                         "Args: {ref} (payout external_id like LAZADA-PO-00012)", payout_breakdown),
    "open_exceptions": ("Problems Kita found that are still open. Args: {}", open_exceptions),
    "pending_matches": ("Listing-to-product matches waiting for the seller's review. Args: {}",
                        pending_matches),
    "month_summary": ("A month's totals from gross sales to net, plus cash received and owed. "
                      "Args: {month} as YYYY-MM", month_summary),
    "withholding_status": ("RR 16-2023 withholding and 2307 status by platform and quarter. "
                           "Args: {}", withholding_status),
    "search_rules": ("Search Kita's guides on fees, payouts, COD, returns, RR 16-2023 and 2307s. "
                     "Args: {query}", search_rules),
}


def call_tool(db: Session, name: str, args: dict[str, Any]) -> ToolResult:
    if name not in TOOLS:
        return ToolResult(f"Unknown tool {name}. Tools: {sorted(TOOLS)}", ok=False)
    fn = TOOLS[name][1]
    try:
        return fn(db, **{k: str(v) for k, v in args.items()})
    except TypeError as exc:
        return ToolResult(f"Bad arguments for {name}: {exc}", ok=False)
