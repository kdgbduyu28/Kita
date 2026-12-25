import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from kita.ai.router import AllRoutesFailed, routes_for
from kita.api.lender import share_url
from kita.auth.deps import CurrentUser, SellerDB
from kita.copilot.agent import answer
from kita.domain.actions import PROPOSAL_TTL, ActionError, execute
from kita.domain.reconciliation import ledger_as_of
from kita.models import CopilotMessage, CopilotProposal, EvalCandidate, MCPToken

router = APIRouter(tags=["copilot"])
USER_DAILY_LIMIT = 20
SELLER_DAILY_LIMIT = 300
FIXTURES = Path(__file__).resolve().parents[1] / "demo" / "fixtures" / "copilot_answers.json"

SUGGESTIONS = [
    "Why was my Lazada payout lower than the week before?",
    "How much did Shopee keep in commission and fees last month?",
    "Which problems should I fix first?",
    "Am I missing any 2307s?",
    "How much cash is still owed to me, by platform?",
    "How does the 1% withholding on my payouts work?",
]


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class ProposalOut(BaseModel):
    id: UUID
    message_id: UUID
    kind: str
    summary: str
    reason: str | None
    status: str
    result: dict[str, Any] | None
    expires_at: datetime
    share_url: str | None = None  # only in the approve response, shown once


def _proposal_out(p: CopilotProposal, share: str | None = None) -> ProposalOut:
    return ProposalOut(id=p.id, message_id=p.message_id, kind=p.kind, summary=p.summary,
                       reason=p.reason, status=p.status, result=p.result,
                       expires_at=p.expires_at, share_url=share)


class AnswerOut(BaseModel):
    message_id: UUID
    text: str
    citations: list[dict[str, str]]
    unsupported_amounts: list[str]
    route: str | None
    steps: list[dict[str, Any]]
    cached: bool = False
    proposals: list[ProposalOut] = []


class FeedbackIn(BaseModel):
    feedback: Literal["up", "down"]
    note: str = Field(default="", max_length=1000)


class TokenOut(BaseModel):
    token: str
    note: str


@lru_cache(maxsize=1)
def cached_answers() -> dict[str, dict[str, Any]]:
    try:
        data: dict[str, dict[str, Any]] = json.loads(FIXTURES.read_text())
        return data
    except (OSError, json.JSONDecodeError):
        return {}


@router.get("/copilot/suggestions")
def suggestions() -> list[str]:
    return SUGGESTIONS


@router.post("/copilot/ask")
def ask(
    db: SellerDB, user: CurrentUser, body: AskIn,
    x_claude_key: Annotated[str | None, Header()] = None,
) -> AnswerOut:
    question = body.question.strip()
    since = datetime.now(UTC) - timedelta(days=1)
    mine = db.scalar(select(func.count()).select_from(CopilotMessage).where(
        CopilotMessage.user_id == user.id, CopilotMessage.created_at >= since))
    everyone = db.scalar(select(func.count()).select_from(CopilotMessage).where(
        CopilotMessage.created_at >= since))
    # Written for the demo shop, so nobody else may be given those numbers.
    cached = cached_answers().get(question) if user.is_demo else None
    over = (mine or 0) >= USER_DAILY_LIMIT or (everyone or 0) >= SELLER_DAILY_LIMIT
    if cached is None and over:
        raise HTTPException(429, "the copilot has answered its limit for today; try again tomorrow")

    if cached is not None:
        result: dict[str, Any] = {**cached, "route": "cached"}
    else:
        routes = routes_for("copilot", source="sample" if user.is_demo else "upload",
                            claude_key=x_claude_key)
        if not routes:
            raise HTTPException(503, "the copilot is resting: no AI model is available right now")
        latest = ledger_as_of(db)
        try:
            a = answer(db, question, routes, month_hint=f"{latest:%Y-%m}" if latest else None)
        except AllRoutesFailed as exc:
            raise HTTPException(503, "the AI models couldn't answer; try again later") from exc
        result = {"text": a.text, "citations": a.citations,
                  "unsupported_amounts": a.unsupported_amounts, "route": a.route,
                  "steps": [s.__dict__ for s in a.steps],
                  "proposals": [p.__dict__ for p in a.proposals]}
    msg = CopilotMessage(seller_id=user.seller_id, user_id=user.id, question=question,
                         answer=result, route=result["route"], steps=result.get("steps", []))
    db.add(msg)
    db.flush()
    # Cached answers never carry proposals: a stored proposal would point at stale rows.
    proposals = []
    if cached is None:
        expires = datetime.now(UTC) + PROPOSAL_TTL
        for d in result.get("proposals", []):
            p = CopilotProposal(seller_id=user.seller_id, message_id=msg.id, kind=d["kind"],
                                args=d["args"], summary=d["summary"], reason=d["reason"] or None,
                                expires_at=expires)
            db.add(p)
            proposals.append(p)
        db.flush()
    return AnswerOut(message_id=msg.id, text=result["text"], citations=result["citations"],
                     unsupported_amounts=result.get("unsupported_amounts", []),
                     route=result["route"], steps=result.get("steps", []),
                     cached=cached is not None, proposals=[_proposal_out(p) for p in proposals])


@router.post("/copilot/messages/{message_id}/feedback", status_code=204)
def feedback(db: SellerDB, message_id: UUID, body: FeedbackIn) -> None:
    msg = db.get(CopilotMessage, message_id)
    if msg is None:
        raise HTTPException(404, "message not found")
    msg.feedback = body.feedback
    msg.feedback_note = body.note.strip() or None
    if body.feedback == "down":
        # Bad answers become candidate eval cases for the owner to review.
        db.add(EvalCandidate(seller_id=msg.seller_id, source="copilot", ref_id=msg.id,
                             payload={"question": msg.question, "answer": msg.answer,
                                      "note": msg.feedback_note}))
    db.flush()


@router.post("/mcp/tokens")
def create_mcp_token(db: SellerDB, user: CurrentUser) -> TokenOut:
    if user.is_demo:
        raise HTTPException(403, "MCP tokens aren't available for the shared demo account")
    raw = "kita_mcp_" + secrets.token_urlsafe(32)
    db.add(MCPToken(token_hash=hashlib.sha256(raw.encode()).digest(), seller_id=user.seller_id))
    db.flush()
    return TokenOut(
        token=raw, note="Shown once. Set it as KITA_MCP_TOKEN for `python -m kita.mcp_server`."
    )


def _pending(db: SellerDB, proposal_id: UUID) -> CopilotProposal:
    p = db.get(CopilotProposal, proposal_id, with_for_update=True)
    if p is None:
        raise HTTPException(404, "proposal not found")
    if p.status == "expired" or (p.status == "pending" and p.expires_at <= datetime.now(UTC)):
        raise HTTPException(410, "this proposal expired; ask the copilot again")
    if p.status != "pending":
        raise HTTPException(409, f"this proposal is already {p.status}")
    return p


@router.get("/copilot/proposals")
def list_proposals(
    db: SellerDB, status: Literal["pending", "approved", "rejected", "expired", "failed",
                                  "all"] = "pending",
) -> list[ProposalOut]:
    q = select(CopilotProposal).order_by(CopilotProposal.created_at.desc()).limit(50)
    if status == "pending":
        q = q.where(CopilotProposal.status == "pending",
                    CopilotProposal.expires_at > datetime.now(UTC))
    elif status != "all":
        q = q.where(CopilotProposal.status == status)
    return [_proposal_out(p) for p in db.scalars(q).all()]


@router.post("/copilot/proposals/{proposal_id}/approve")
def approve(db: SellerDB, user: CurrentUser, proposal_id: UUID, request: Request) -> ProposalOut:
    p = _pending(db, proposal_id)
    p.decided_by, p.decided_at = user.id, datetime.now(UTC)
    try:
        # A savepoint, so a failed change leaves nothing half-done but the proposal's status.
        with db.begin_nested():
            result = execute(db, user.seller_id, p.kind, p.args)
    except ActionError as exc:
        p.status, p.result = "failed", {"error": exc.message}
        db.flush()
        return _proposal_out(p)
    token = result.pop("token", None)
    p.status, p.result = "approved", result
    db.flush()
    return _proposal_out(p, share=share_url(request, token) if token else None)


@router.post("/copilot/proposals/{proposal_id}/reject")
def reject(db: SellerDB, user: CurrentUser, proposal_id: UUID) -> ProposalOut:
    p = _pending(db, proposal_id)
    p.status, p.decided_by, p.decided_at = "rejected", user.id, datetime.now(UTC)
    # A rejected suggestion is worth a look when tuning the copilot.
    db.add(EvalCandidate(seller_id=p.seller_id, source="copilot", ref_id=p.message_id,
                         payload={"rejected_proposal": {"kind": p.kind, "args": p.args,
                                                        "summary": p.summary}}))
    db.flush()
    return _proposal_out(p)
