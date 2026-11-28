import hashlib
import json
import secrets
from datetime import UTC, datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select

from kita.ai.router import AllRoutesFailed, routes_for
from kita.auth.deps import CurrentUser, SellerDB
from kita.copilot.agent import answer
from kita.domain.reconciliation import ledger_as_of
from kita.models import CopilotMessage, EvalCandidate, MCPToken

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


class AnswerOut(BaseModel):
    message_id: UUID
    text: str
    citations: list[dict[str, str]]
    unsupported_amounts: list[str]
    route: str | None
    steps: list[dict[str, Any]]
    cached: bool = False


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
    cached = cached_answers().get(question)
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
                  "steps": [s.__dict__ for s in a.steps]}
    msg = CopilotMessage(seller_id=user.seller_id, user_id=user.id, question=question,
                         answer=result, route=result["route"], steps=result.get("steps", []))
    db.add(msg)
    db.flush()
    return AnswerOut(message_id=msg.id, text=result["text"], citations=result["citations"],
                     unsupported_amounts=result.get("unsupported_amounts", []),
                     route=result["route"], steps=result.get("steps", []),
                     cached=cached is not None)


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
