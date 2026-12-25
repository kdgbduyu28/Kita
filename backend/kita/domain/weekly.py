"""The weekly summary: what reconciliation found, what got settled, and which 2307s to chase.

"This week" is when Kita recorded something (Manila dates), not the business date it happened on:
a report imported today can be about last month, and it is still news this week.
"""

from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from kita.domain.reconciliation import ledger_as_of
from kita.domain.withholding import quarter_bounds, withholding_summary
from kita.models import ExceptionRow
from kita.money import format_php
from kita.timeutil import MANILA, manila_date

# Kinds whose amount is money the seller may be missing. The rest (a combined deposit, an unusual
# rate, a 2307) are worth a look but add nothing to the total.
MONEY_KINDS = frozenset({
    "payout_mismatch", "missing_deposit", "stuck_cod", "return_without_refund", "duplicate_fee",
})
KIND_LABELS = {
    "payout_mismatch": "Payout doesn't add up",
    "missing_deposit": "Deposit missing",
    "combined_deposit": "Two payouts, one deposit",
    "stuck_cod": "COD remittance stuck",
    "return_without_refund": "Return with no refund",
    "duplicate_fee": "Fee charged twice",
    "unusual_payout": "Unusual payout",
    "missing_2307": "BIR 2307 missing",
    "2307_mismatch": "BIR 2307 doesn't match",
}
TOP = 5


@dataclass(frozen=True)
class KindTotal:
    kind: str
    label: str
    count: int
    amount: int


@dataclass(frozen=True)
class Missing2307:
    channel: str
    period: str
    withheld: int
    days_since_quarter_end: int


@dataclass(frozen=True)
class WeeklySummary:
    week_start: date
    week_end: date
    new_count: int
    new_amount: int
    settled_count: int
    settled_amount: int
    open_count: int
    open_amount: int
    open_by_kind: list[KindTotal]
    top_open: list[dict[str, Any]]
    missing_2307s: list[Missing2307]
    text: str

    @property
    def quiet(self) -> bool:
        return not (self.new_count or self.settled_count or self.open_count or self.missing_2307s)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def _amount(r: ExceptionRow) -> int:
    """What a problem may be worth. A payout that came in too high has nothing to recover."""
    if r.kind == "payout_mismatch":
        return max(0, r.amount_centavos)
    return abs(r.amount_centavos)


def _money(rows: list[ExceptionRow]) -> int:
    return sum(_amount(r) for r in rows if r.kind in MONEY_KINDS)


def weekly_summary(db: Session, week_end: date) -> WeeklySummary:
    """The seven Manila days ending on `week_end`, plus everything still open now."""
    start = week_end - timedelta(days=6)
    since = datetime.combine(start, time.min, MANILA)
    until = datetime.combine(week_end + timedelta(days=1), time.min, MANILA)
    new = list(db.scalars(select(ExceptionRow).where(
        ExceptionRow.created_at >= since, ExceptionRow.created_at < until)))
    settled = list(db.scalars(select(ExceptionRow).where(
        ExceptionRow.status == "resolved",
        ExceptionRow.resolved_at >= since, ExceptionRow.resolved_at < until)))
    still_open = list(db.scalars(select(ExceptionRow).where(ExceptionRow.status == "open")))

    groups: defaultdict[str, list[ExceptionRow]] = defaultdict(list)
    for r in still_open:
        groups[r.kind].append(r)
    by_kind = sorted(
        (KindTotal(k, KIND_LABELS.get(k, k), len(v), sum(map(_amount, v)))
         for k, v in groups.items()),
        key=lambda t: (t.kind not in MONEY_KINDS, -t.amount, t.kind),
    )
    top = sorted((r for r in still_open if r.kind in MONEY_KINDS and _amount(r)),
                 key=lambda r: (-_amount(r), r.title))[:TOP]

    # The same date reconciliation uses, so the two never disagree about what is missing.
    as_of = ledger_as_of(db) or week_end
    # One the seller chose to ignore is not chased again.
    ignored = set(db.scalars(select(ExceptionRow.key).where(
        ExceptionRow.kind == "missing_2307", ExceptionRow.status == "ignored")))
    missing = [
        Missing2307(r.channel_name, r.period, r.ledger_withheld,
                    (as_of - quarter_bounds(r.period)[1]).days)
        for r in withholding_summary(db, as_of)
        if r.status == "missing" and f"{r.channel_id}:{r.period}" not in ignored
    ]
    summary = WeeklySummary(
        week_start=start, week_end=week_end,
        new_count=len(new), new_amount=_money(new),
        settled_count=len(settled), settled_amount=_money(settled),
        open_count=len(still_open), open_amount=_money(still_open),
        open_by_kind=by_kind,
        top_open=[{"id": str(r.id), "kind": r.kind, "title": r.title,
                   "amount": _amount(r), "since": manila_date(r.created_at)}
                  for r in top],
        missing_2307s=missing, text="",
    )
    return WeeklySummary(**{**summary.__dict__, "text": render_text(summary)})


def _n(count: int, one: str) -> str:
    return f"{count} {one}{'' if count == 1 else 's'}"


def render_text(s: WeeklySummary) -> str:
    """Plain text to paste into a chat or an email."""
    lines = [f"Kita weekly summary, {s.week_start:%b} {s.week_start.day} to "
             f"{s.week_end:%b} {s.week_end.day}, {s.week_end.year}"]
    if s.quiet:
        return "\n".join([*lines, "Nothing to chase: no open problems and no missing 2307s."])
    lines += [
        f"Found this week: {_n(s.new_count, 'problem')}, {format_php(s.new_amount)}",
        f"Settled this week: {_n(s.settled_count, 'problem')}, {format_php(s.settled_amount)}",
        f"Still open: {_n(s.open_count, 'problem')}, {format_php(s.open_amount)} to recover",
    ]
    if s.top_open:
        lines += ["", "Biggest open problems:", *(f"- {t['title']}" for t in s.top_open)]
    if s.missing_2307s:
        lines += ["", "BIR 2307s to ask for:", *(
            f"- {m.channel}, {m.period}: {format_php(m.withheld)} withheld, "
            f"quarter ended {m.days_since_quarter_end} days ago" for m in s.missing_2307s)]
    return "\n".join(lines)
