from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import case, func, select

from kita.ai.explainer import explain
from kita.ai.router import AllRoutesFailed, routes_for
from kita.auth.deps import CurrentUser, SellerDB
from kita.auth.limits import use_ai
from kita.domain.actions import ActionError, resolve_exception
from kita.domain.reconciliation import run_reconciliation
from kita.domain.weekly import KindTotal, Missing2307, weekly_summary
from kita.integrations.webhook import send_exceptions
from kita.models import BankTransaction, Channel, MoneyEvent, Order, Payout, PayoutDepositMatch
from kita.models.recon import ExceptionRow
from kita.timeutil import manila_today

router = APIRouter(tags=["reconciliation"])


class ExceptionOut(BaseModel):
    id: UUID
    kind: str
    severity: str
    status: str
    title: str
    amount: int
    channel_id: UUID | None
    evidence: dict[str, Any]
    explanation: str | None
    explanation_method: str | None
    explanation_route: str | None
    detected_on: date
    resolution_note: str | None


class ReconOut(BaseModel):
    as_of: date
    created: int
    still_open: int
    auto_resolved: int
    matched_deposits: int


class TopOpenOut(BaseModel):
    id: UUID
    kind: str
    title: str
    amount: int
    since: date


class WeeklyOut(BaseModel):
    week_start: date
    week_end: date
    new_count: int
    new_amount: int
    settled_count: int
    settled_amount: int
    open_count: int
    open_amount: int
    open_by_kind: list[KindTotal]
    top_open: list[TopOpenOut]
    missing_2307s: list[Missing2307]
    text: str


class ResolveIn(BaseModel):
    status: Literal["resolved", "ignored"]
    note: str = ""


class DepositOut(BaseModel):
    id: UUID
    posted_on: date
    amount: int
    method: str
    description: str


class PayoutRowOut(BaseModel):
    id: UUID
    channel_id: UUID
    channel_name: str
    external_id: str
    paid_on: date
    amount: int
    events_total: int
    gap: int
    deposit: DepositOut | None
    issues: list[str]


class PayoutDetailOut(PayoutRowOut):
    breakdown: dict[str, int]
    orders: list[dict[str, Any]]


def _exc_out(e: ExceptionRow) -> ExceptionOut:
    return ExceptionOut(
        id=e.id, kind=e.kind, severity=e.severity, status=e.status, title=e.title,
        amount=e.amount_centavos, channel_id=e.channel_id, evidence=e.evidence,
        explanation=e.explanation, explanation_method=e.explanation_method,
        explanation_route=e.explanation_route, detected_on=e.detected_on,
        resolution_note=e.resolution_note,
    )


@router.post("/reconciliation/run")
def run(db: SellerDB, user: CurrentUser, background: BackgroundTasks) -> ReconOut:
    summary = run_reconciliation(db, user.seller_id)
    if summary.new_exception_ids:
        rows = db.scalars(
            select(ExceptionRow).where(ExceptionRow.id.in_(summary.new_exception_ids))
        ).all()
        background.add_task(send_exceptions, [
            {"id": str(r.id), "kind": r.kind, "severity": r.severity, "title": r.title,
             "amount_centavos": r.amount_centavos, "explanation": r.explanation} for r in rows
        ])
    return ReconOut(as_of=summary.as_of, created=summary.created, still_open=summary.still_open,
                    auto_resolved=summary.auto_resolved, matched_deposits=summary.matched_deposits)


@router.get("/exceptions")
def list_exceptions(
    db: SellerDB, status: Literal["open", "resolved", "ignored", "all"] = "open"
) -> list[ExceptionOut]:
    q = select(ExceptionRow)
    if status != "all":
        q = q.where(ExceptionRow.status == status)
    severity_order = case({"high": 0, "medium": 1}, value=ExceptionRow.severity, else_=2)
    rows = db.scalars(q.order_by(severity_order, ExceptionRow.detected_on.desc())).all()
    return [_exc_out(r) for r in rows]


@router.get("/exceptions/weekly")
def weekly(db: SellerDB) -> WeeklyOut:
    """The last seven days, today included, and what is still open."""
    return WeeklyOut.model_validate(weekly_summary(db, manila_today()).as_dict())


def _get_exc(db: SellerDB, exc_id: UUID) -> ExceptionRow:
    row = db.get(ExceptionRow, exc_id)
    if row is None:
        raise HTTPException(404, "exception not found")
    return row


@router.post("/exceptions/{exc_id}/resolve")
def resolve(db: SellerDB, exc_id: UUID, body: ResolveIn) -> ExceptionOut:
    try:
        row = resolve_exception(db, exc_id, body.status, body.note)
    except ActionError as exc:
        raise HTTPException(exc.status, exc.message) from exc
    return _exc_out(row)


@router.post("/exceptions/{exc_id}/explain")
def ask_ai(
    db: SellerDB,
    user: CurrentUser,
    exc_id: UUID,
    x_claude_key: Annotated[str | None, Header()] = None,
) -> ExceptionOut:
    row = _get_exc(db, exc_id)
    # Demo data is synthetic, so the demo may use the free hosted tier.
    routes = routes_for("explain_exception", source="sample" if user.is_demo else "upload",
                        claude_key=x_claude_key)
    if not routes:
        raise HTTPException(503, "no AI model is available right now; the explanation above is "
                                 "Kita's built-in one")
    use_ai(user.id)
    try:
        result, label = explain(db, row, routes)
    except AllRoutesFailed as exc:
        raise HTTPException(503, "the AI models couldn't answer just now; try again later") from exc
    row.explanation = (
        f"{result.summary}\n\nLikely cause: {result.likely_cause}\n\n"
        f"What to do: {result.suggested_action}"
    )
    row.explanation_method = "llm"
    row.explanation_route = label
    db.flush()
    return _exc_out(row)


def _payout_rows(
    db: SellerDB, where: list[Any], limit: int | None = 500
) -> list[PayoutRowOut]:
    total = func.coalesce(func.sum(MoneyEvent.amount_centavos), 0)
    rows = db.execute(
        select(Payout, Channel.display_name, total, func.count(MoneyEvent.id))
        .join(Channel, Channel.id == Payout.channel_id)
        .outerjoin(MoneyEvent, MoneyEvent.payout_id == Payout.id)
        .where(*where)
        .group_by(Payout.id, Channel.display_name)
        .order_by(Payout.paid_on.desc(), Payout.external_id.desc())
        .limit(limit)
    ).all()
    ids = [r[0].id for r in rows]
    deposits = {
        m.payout_id: (m, t)
        for m, t in db.execute(
            select(PayoutDepositMatch, BankTransaction)
            .join(BankTransaction, BankTransaction.id == PayoutDepositMatch.bank_txn_id)
            .where(PayoutDepositMatch.payout_id.in_(ids))
        ).all()
    } if ids else {}
    issues: dict[str, list[str]] = {}
    for e in db.scalars(select(ExceptionRow).where(ExceptionRow.status == "open")).all():
        for pid in (e.evidence or {}).get("payout_ids", []):
            issues.setdefault(pid, []).append(e.kind)
    out = []
    for p, name, events_total, events in rows:
        dep = deposits.get(p.id)
        out.append(PayoutRowOut(
            id=p.id, channel_id=p.channel_id, channel_name=name, external_id=p.external_id,
            paid_on=p.paid_on, amount=p.amount_centavos, events_total=int(events_total),
            # Without itemised payments (PayMongo) there is nothing to compare the payout with.
            gap=int(events_total) - p.amount_centavos if events else 0,
            deposit=DepositOut(id=dep[1].id, posted_on=dep[1].posted_on,
                               amount=dep[1].amount_centavos, method=dep[0].method,
                               description=dep[1].description) if dep else None,
            issues=issues.get(str(p.id), []),
        ))
    return out


@router.get("/payouts")
def list_payouts(
    db: SellerDB, channel_id: UUID | None = None,
    status: Literal["all", "issues"] = "all",
) -> list[PayoutRowOut]:
    where = [Payout.channel_id == channel_id] if channel_id else []
    if status == "all":
        return _payout_rows(db, where)
    # An old problem is still a problem: look through every payout, not the latest page.
    return [r for r in _payout_rows(db, where, limit=None) if r.issues or r.gap]


@router.get("/payouts/{payout_id}")
def payout_detail(db: SellerDB, payout_id: UUID) -> PayoutDetailOut:
    rows = _payout_rows(db, [Payout.id == payout_id])
    if not rows:
        raise HTTPException(404, "payout not found")
    breakdown = dict(db.execute(
        select(MoneyEvent.type, func.sum(MoneyEvent.amount_centavos))
        .where(MoneyEvent.payout_id == payout_id).group_by(MoneyEvent.type)
    ).all())
    orders = db.execute(
        select(Order.id, Order.external_id, func.sum(MoneyEvent.amount_centavos))
        .join(MoneyEvent, MoneyEvent.order_id == Order.id)
        .where(MoneyEvent.payout_id == payout_id)
        .group_by(Order.id).order_by(Order.external_id).limit(300)
    ).all()
    return PayoutDetailOut(
        **rows[0].model_dump(),
        breakdown={k: int(v) for k, v in breakdown.items()},
        orders=[{"id": str(o), "external_id": ext, "net": int(n)} for o, ext, n in orders],
    )
