"""Deterministic reconciliation: payouts vs their events, payouts vs deposits, and order checks.

Every finding is an idempotent row in `exceptions`, keyed by (kind, key).
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from kita.domain.anomaly import Z_THRESHOLD, payout_take_rates
from kita.models import (
    BankTransaction,
    Channel,
    ExceptionRow,
    MoneyEvent,
    Order,
    Payout,
    PayoutDepositMatch,
)
from kita.money import format_php
from kita.timeutil import manila_today

DEPOSIT_WINDOW = {"bank": 3, "gcash": 1}
REFERENCE_DAYS = 30  # a late deposit that names the payout is still that payout's
COMBINED_DAYS = 10  # two payouts further apart than this don't arrive together
MIN_REFERENCE = 6  # shorter references turn up in descriptions by chance
STUCK_COD_DAYS = 14
GONE = "no longer detected"
FEE_TYPES = ("commission", "transaction_fee", "service_fee", "shipping_fee_charged")


@dataclass
class ExceptionDraft:
    kind: str
    key: str
    severity: str
    title: str
    amount_centavos: int
    channel_id: UUID | None
    evidence: dict[str, list[str]] = field(default_factory=dict)
    facts: dict[str, Any] = field(default_factory=dict)  # for the template explanation


@dataclass
class ReconSummary:
    as_of: date
    created: int
    still_open: int
    auto_resolved: int
    matched_deposits: int
    new_exception_ids: list[UUID]


def ledger_as_of(db: Session) -> date | None:
    """The latest business date in the ledger. Checks run "as of" this date, so old data
    (like the fixed demo year) doesn't look overdue as real time passes."""
    return db.scalar(select(func.max(MoneyEvent.occurred_on)))


def _channel_names(db: Session) -> dict[UUID, str]:
    return dict(db.execute(select(Channel.id, Channel.display_name)).all())


def check_payout_sums(db: Session) -> list[ExceptionDraft]:
    total = func.coalesce(func.sum(MoneyEvent.amount_centavos), 0)
    rows = db.execute(
        select(Payout.id, Payout.channel_id, Payout.external_id, Payout.paid_on,
               Payout.amount_centavos, total)
        # Some channels (PayMongo) don't say which payments a payout covers. With nothing linked
        # there is nothing to add up.
        .join(MoneyEvent, MoneyEvent.payout_id == Payout.id)
        .group_by(Payout.id)
        .having(Payout.amount_centavos != total)
    ).all()
    names = _channel_names(db)
    drafts = []
    for pid, cid, ext, paid_on, amount, events_sum in rows:
        gap = int(events_sum) - amount
        word = "short" if gap > 0 else "over"
        drafts.append(ExceptionDraft(
            kind="payout_mismatch", key=str(pid), severity="high",
            title=f"{names[cid]} payout {ext} on {paid_on:%b %d} is {format_php(abs(gap))} {word}",
            amount_centavos=gap, channel_id=cid, evidence={"payout_ids": [str(pid)]},
            facts={"channel": names[cid], "payout": ext, "paid_on": paid_on.isoformat(),
                   "expected": format_php(int(events_sum)), "paid": format_php(amount),
                   "gap": format_php(abs(gap)), "direction": word},
        ))
    return drafts


def match_deposits(db: Session, as_of: date) -> tuple[int, list[ExceptionDraft]]:
    """Match payouts to bank/GCash deposits: by reference, then by amount, then two payouts in
    one deposit."""
    db.execute(delete(PayoutDepositMatch))
    payouts = db.execute(
        select(Payout.id, Payout.channel_id, Payout.external_id, Payout.paid_on,
               Payout.amount_centavos, Payout.destination, Payout.seller_id,
               Payout.reference)
        .where(Payout.amount_centavos > 0)  # nothing arrives for a zero or negative payout
        .order_by(Payout.paid_on, Payout.external_id)
    ).all()
    deposits = db.execute(
        select(BankTransaction.id, BankTransaction.account, BankTransaction.posted_on,
               BankTransaction.amount_centavos, BankTransaction.reference,
               BankTransaction.description)
        .where(BankTransaction.amount_centavos > 0)
        .order_by(BankTransaction.posted_on, BankTransaction.id)
    ).all()
    # Where each account's statement starts and ends. Money out counts too: it shows that the
    # account was being read then.
    covered = {account: (first, last) for account, first, last in db.execute(
        select(BankTransaction.account, func.min(BankTransaction.posted_on),
               func.max(BankTransaction.posted_on)).group_by(BankTransaction.account)).all()}
    by_amount: defaultdict[tuple[str, int], list[tuple[UUID, date, str]]] = defaultdict(list)
    for dep, account, posted, amount, reference, description in deposits:
        by_amount[(account, amount)].append((dep, posted, f"{reference or ''} {description}"))
    used: set[UUID] = set()
    matches: list[dict[str, Any]] = []
    unmatched = []

    def take(account: str, amount: int, earliest: date, latest: date,
             reference: str = "") -> UUID | None:
        for dep_id, posted, words in by_amount.get((account, amount), []):
            if dep_id not in used and earliest <= posted <= latest and reference in words:
                used.add(dep_id)
                return dep_id
        return None

    # Deposits that name a payout go first, so an equal amount can't take another payout's money.
    named = {p.id: did for p in payouts if len(p.reference) >= MIN_REFERENCE and (
        did := take(p.destination, p.amount_centavos, p.paid_on,
                    p.paid_on + timedelta(days=REFERENCE_DAYS), p.reference))}
    for p in payouts:
        window = DEPOSIT_WINDOW.get(p.destination, 3)
        did = named.get(p.id) or take(p.destination, p.amount_centavos, p.paid_on,
                                      p.paid_on + timedelta(days=window))
        if did:
            matches.append({"seller_id": p.seller_id, "payout_id": p.id, "bank_txn_id": did,
                            "method": "exact"})
        else:
            unmatched.append(p)

    names = _channel_names(db)
    drafts: list[ExceptionDraft] = []
    combined: set[UUID] = set()
    by_channel: defaultdict[UUID, list[Any]] = defaultdict(list)
    for p in unmatched:
        by_channel[p.channel_id].append(p)
    for items in by_channel.values():
        for a, b in zip(items, items[1:], strict=False):
            if a.id in combined or b.id in combined:
                continue
            if a.destination != b.destination or (b.paid_on - a.paid_on).days > COMBINED_DAYS:
                continue
            window = DEPOSIT_WINDOW.get(b.destination, 3)
            did = take(b.destination, a.amount_centavos + b.amount_centavos, b.paid_on,
                       b.paid_on + timedelta(days=window))
            if did:
                combined.update({a.id, b.id})
                for p in (a, b):
                    matches.append({"seller_id": p.seller_id, "payout_id": p.id,
                                    "bank_txn_id": did, "method": "combined"})
                drafts.append(ExceptionDraft(
                    kind="combined_deposit", key=f"{a.id}+{b.id}", severity="low",
                    title=f"Two {names[a.channel_id]} payouts arrived as one deposit",
                    amount_centavos=0, channel_id=a.channel_id,
                    evidence={"payout_ids": [str(a.id), str(b.id)], "bank_txn_ids": [str(did)]},
                    facts={"channel": names[a.channel_id], "payouts": f"{a.external_id} and "
                           f"{b.external_id}",
                           "total": format_php(a.amount_centavos + b.amount_centavos)},
                ))
    for p in unmatched:
        if p.id in combined:
            continue
        due = p.paid_on + timedelta(days=DEPOSIT_WINDOW.get(p.destination, 3))
        first, last = covered.get(p.destination, (date.max, date.min))
        # Only say money is missing when the account's own statement covers those days.
        if due < as_of and first <= p.paid_on and last >= due:
            where = "GCash" if p.destination == "gcash" else "bank account"
            drafts.append(ExceptionDraft(
                kind="missing_deposit", key=str(p.id), severity="high",
                title=f"{names[p.channel_id]} payout {p.external_id} never reached your {where}",
                amount_centavos=p.amount_centavos, channel_id=p.channel_id,
                evidence={"payout_ids": [str(p.id)]},
                facts={"channel": names[p.channel_id], "payout": p.external_id,
                       "amount": format_php(p.amount_centavos), "where": where},
            ))
    if matches:
        db.execute(pg_insert(PayoutDepositMatch).values(matches))
    return len(matches), drafts


def find_stuck_cod(db: Session, as_of: date) -> list[ExceptionDraft]:
    cutoff = as_of - timedelta(days=STUCK_COD_DAYS)
    unpaid = func.sum(MoneyEvent.amount_centavos)
    rows = db.execute(
        select(Order.id, Order.external_id, Order.channel_id, Order.completed_on, unpaid)
        .join(MoneyEvent, MoneyEvent.order_id == Order.id)
        .where(Order.payment_method == "cod", Order.status == "completed",
               Order.completed_on <= cutoff, MoneyEvent.payout_id.is_(None))
        .group_by(Order.id)
        .having(unpaid > 0)
    ).all()
    names = _channel_names(db)
    return [
        ExceptionDraft(
            kind="stuck_cod", key=str(oid), severity="medium",
            title=f"COD order {ext} on {names[cid]} was delivered but never paid out",
            amount_centavos=int(amount), channel_id=cid, evidence={"order_ids": [str(oid)]},
            # completed_on is non-null here: the query filters on it.
            facts={"channel": names[cid], "order": ext, "completed_on": done.isoformat(),  # type: ignore[union-attr]
                   "days": (as_of - done).days, "amount": format_php(int(amount))},  # type: ignore[operator]
        )
        for oid, ext, cid, done, amount in rows
    ]


def find_missing_refunds(db: Session) -> list[ExceptionDraft]:
    has_refund = (
        select(MoneyEvent.id)
        .where(MoneyEvent.order_id == Order.id, MoneyEvent.type == "refund")
        .exists()
    )
    rows = db.execute(
        select(Order.id, Order.external_id, Order.channel_id, Order.gross_centavos)
        # Without any money recorded (Shopify sends orders only) there is no refund to look for.
        .where(Order.status == "returned", ~has_refund,
               select(MoneyEvent.id).where(MoneyEvent.order_id == Order.id).exists())
    ).all()
    names = _channel_names(db)
    return [
        ExceptionDraft(
            kind="return_without_refund", key=str(oid), severity="medium",
            title=f"Returned order {ext} on {names[cid]} has no refund recorded",
            amount_centavos=gross, channel_id=cid, evidence={"order_ids": [str(oid)]},
            facts={"channel": names[cid], "order": ext, "gross": format_php(gross)},
        )
        for oid, ext, cid, gross in rows
    ]


def find_duplicate_fees(db: Session) -> list[ExceptionDraft]:
    """The same charge more often than the order has sales. An order settled item by item has one
    fee per item, and two different amounts aren't one fee charged twice."""
    rows = db.execute(
        select(MoneyEvent.order_id, MoneyEvent.type, MoneyEvent.channel_id,
               MoneyEvent.amount_centavos, func.count(), func.array_agg(MoneyEvent.id))
        # Charges only: a fee given back with a refund isn't a second charge.
        .where(MoneyEvent.type.in_(FEE_TYPES), MoneyEvent.order_id.is_not(None),
               MoneyEvent.amount_centavos < 0)
        .group_by(MoneyEvent.order_id, MoneyEvent.type, MoneyEvent.channel_id,
                  MoneyEvent.amount_centavos)
        .having(func.count() > 1)
        .order_by(MoneyEvent.order_id, MoneyEvent.type, MoneyEvent.amount_centavos)
    ).all()
    if not rows:
        return []
    names = _channel_names(db)
    order_ids = {r[0] for r in rows}
    orders = dict(db.execute(
        select(Order.id, Order.external_id).where(Order.id.in_(order_ids))
    ).all())
    sales = dict(db.execute(
        select(MoneyEvent.order_id, func.count())
        .where(MoneyEvent.order_id.in_(order_ids), MoneyEvent.type == "sale",
               MoneyEvent.amount_centavos > 0)
        .group_by(MoneyEvent.order_id)
    ).all())
    label = {"shipping_fee_charged": "shipping fee", "transaction_fee": "transaction fee",
             "service_fee": "service fee", "commission": "commission"}
    drafts: dict[str, ExceptionDraft] = {}
    for oid, type_, cid, fee, n, ids in rows:
        if oid is None:  # the query leaves these out; mypy can't tell
            continue
        extra = -int(fee) * (n - max(1, sales.get(oid, 0)))
        key = f"{oid}:{type_}"
        if extra <= 0 or key in drafts:
            continue
        drafts[key] = ExceptionDraft(
            kind="duplicate_fee", key=key, severity="high",
            title=f"{names[cid]} charged the {label[type_]} {n} times on order {orders[oid]}",
            amount_centavos=extra, channel_id=cid,
            evidence={"order_ids": [str(oid)], "event_ids": [str(i) for i in ids]},
            facts={"channel": names[cid], "order": orders[oid], "fee": label[type_],
                   "times": n, "extra": format_php(extra)},
        )
    return list(drafts.values())


def find_unusual_payouts(db: Session) -> list[ExceptionDraft]:
    drafts = []
    for s in payout_take_rates(db):
        if abs(s.z) < Z_THRESHOLD:
            continue
        word = "more" if s.z > 0 else "less"
        drafts.append(ExceptionDraft(
            kind="unusual_payout", key=str(s.payout_id), severity="low",
            title=(f"{s.channel_name} kept {s.take_rate:.1%} of sales in one payout, "
                   f"{word} than usual"),
            amount_centavos=0, channel_id=s.channel_id,
            evidence={"payout_ids": [str(s.payout_id)]},
            facts={"channel": s.channel_name, "rate": f"{s.take_rate:.1%}", "z": round(s.z, 1),
                   "word": word},
        ))
    return drafts


def _refresh(row: ExceptionRow, d: ExceptionDraft, explanation: str, as_of: date) -> bool:
    """Bring a known problem up to date. True if it had gone away by itself and is back.

    One the seller resolved or ignored stays as they left it.
    """
    back = row.status == "resolved" and row.resolution_note == GONE
    if row.status != "open" and not back:
        return False
    changed = (row.title, row.amount_centavos) != (d.title, d.amount_centavos)
    if back or changed or row.explanation_method == "template":
        row.explanation, row.explanation_method = explanation, "template"
        row.explanation_route = None
    row.title, row.amount_centavos, row.severity = d.title, d.amount_centavos, d.severity
    row.evidence = d.evidence
    if back:
        row.status, row.resolved_at, row.resolution_note = "open", None, None
        row.detected_on = as_of
    return back


def run_reconciliation(db: Session, seller_id: UUID, as_of: date | None = None) -> ReconSummary:
    from kita.ai.explainer import template_explanation
    from kita.domain.withholding import find_tax_issues

    as_of = as_of or ledger_as_of(db) or manila_today()
    matched, deposit_drafts = match_deposits(db, as_of)
    drafts = (
        check_payout_sums(db) + deposit_drafts + find_stuck_cod(db, as_of)
        + find_missing_refunds(db) + find_duplicate_fees(db) + find_unusual_payouts(db)
        + find_tax_issues(db, as_of)
    )
    found_keys = {(d.kind, d.key) for d in drafts}
    known = {(r.kind, r.key): r for r in db.scalars(select(ExceptionRow))}
    created: list[UUID] = []
    for d in drafts:
        explanation = template_explanation(d.kind, d.facts)
        row = known.get((d.kind, d.key))
        if row is not None:
            if _refresh(row, d, explanation, as_of):
                created.append(row.id)
            continue
        stmt = (
            pg_insert(ExceptionRow)
            .values(
                seller_id=seller_id, kind=d.kind, key=d.key, severity=d.severity, status="open",
                title=d.title, amount_centavos=d.amount_centavos, channel_id=d.channel_id,
                evidence=d.evidence, explanation=explanation,
                explanation_method="template", detected_on=as_of,
            )
            .on_conflict_do_nothing(index_elements=["seller_id", "kind", "key"])
            .returning(ExceptionRow.id)
        )
        new_id = db.execute(stmt).scalar()
        if new_id:
            created.append(new_id)
    db.flush()
    open_rows = db.execute(
        select(ExceptionRow.id, ExceptionRow.kind, ExceptionRow.key)
        .where(ExceptionRow.status == "open")
    ).all()
    stale = [r.id for r in open_rows if (r.kind, r.key) not in found_keys]
    if stale:
        db.execute(
            update(ExceptionRow)
            .where(ExceptionRow.id.in_(stale))
            .values(status="resolved", resolved_at=datetime.now(UTC),
                    resolution_note=GONE)
        )
    return ReconSummary(
        as_of=as_of, created=len(created), still_open=len(open_rows) - len(stale),
        auto_resolved=len(stale), matched_deposits=matched, new_exception_ids=created,
    )
