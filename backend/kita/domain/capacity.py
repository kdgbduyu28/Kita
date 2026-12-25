"""An illustrative borrowing capacity, every line shown. Not a credit decision."""

import statistics
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from kita.models import BankTransaction, ExceptionRow, Payout, PayoutDepositMatch
from kita.rules_data import rule_value

PAYOUT_PROBLEMS = ("payout_mismatch", "missing_deposit")


@dataclass(frozen=True)
class CapacityLine:
    label: str
    value: str
    explanation: str


@dataclass(frozen=True)
class Capacity:
    months: list[tuple[str, int]]  # (YYYY-MM, verified deposits in centavos)
    verified_monthly_cash: int
    stability: float
    reliability: float
    advance_rate: float
    term_months: int
    capacity: int
    lines: list[CapacityLine]
    enough_history: bool


def _month_key(d: date) -> str:
    return f"{d:%Y-%m}"


def verified_months(db: Session, as_of: date, n_months: int) -> list[tuple[str, int]]:
    """Deposits matched to payouts in each of the last full months, oldest first."""
    # Full months only: the current (partial) month is left out.
    months: list[str] = []
    y, m = as_of.year, as_of.month
    for _ in range(n_months):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        months.append(f"{y}-{m:02d}")
    months.reverse()

    deposits = db.execute(
        select(BankTransaction.posted_on, BankTransaction.amount_centavos)
        .where(BankTransaction.id.in_(select(PayoutDepositMatch.bank_txn_id)))
    ).all()
    totals = {k: 0 for k in months}
    for posted, amount in deposits:
        k = _month_key(posted)
        if k in totals:
            totals[k] += amount
    return list(totals.items())


def borrowing_capacity(db: Session, as_of: date) -> Capacity:
    from kita.money import format_php

    n_months = int(rule_value("capacity.history_months", as_of))
    advance = float(rule_value("capacity.advance_rate", as_of))
    term = int(rule_value("capacity.term_months", as_of))
    floor = float(rule_value("capacity.stability_floor", as_of))

    months = verified_months(db, as_of, n_months)
    values = [v for _, v in months]
    have = [v for v in values if v > 0]
    enough = len(have) >= 3

    verified = int(statistics.median(values)) if enough else 0
    mean = statistics.fmean(values) if values else 0
    cv = statistics.pstdev(values) / mean if mean else 1.0
    stability = min(1.0, max(floor, 1 - cv))

    start = date(int(months[0][0][:4]), int(months[0][0][5:]), 1)
    end = as_of.replace(day=1)
    in_window = {str(i) for i in db.scalars(select(Payout.id).where(
        Payout.paid_on >= start, Payout.paid_on < end))}
    total_payouts = len(in_window)
    problems = db.scalars(select(ExceptionRow).where(
        ExceptionRow.status == "open", ExceptionRow.kind.in_(PAYOUT_PROBLEMS))).all()
    flagged = len(in_window & {
        pid for e in problems for pid in (e.evidence or {}).get("payout_ids", [])})
    reliability = (1 - flagged / total_payouts) if total_payouts else 0.0

    capacity = int(Decimal(verified) * Decimal(str(advance)) * Decimal(str(stability))
                   * Decimal(str(reliability)) * term) if enough else 0
    lines = [
        CapacityLine("Verified monthly cash", format_php(verified),
                     "median of deposits matched to payouts over "
                     f"{months[0][0]} to {months[-1][0]}"),
        CapacityLine("Stability", f"{stability:.2f}",
                     f"1 − coefficient of variation of those months, kept between {floor} and 1"),
        CapacityLine("Payout reliability", f"{reliability:.2f}",
                     f"{total_payouts - flagged} of {total_payouts} payouts with no open problem"),
        CapacityLine("Advance rate", f"{advance:.0%}", "illustrative share of monthly cash"),
        CapacityLine("Term", f"{term} months", "illustrative"),
        CapacityLine("Borrowing capacity", format_php(capacity),
                     "verified × stability × reliability × advance rate × term"),
    ]
    return Capacity(months, verified, round(stability, 4), round(reliability, 4), advance, term,
                    capacity, lines, enough)
