"""Changes a seller can make, shared by the app's buttons and by approved copilot proposals.

Every executor runs inside the seller's RLS scope as `kita_app`. A copilot proposal is only a
validated description of one of these calls; it runs here after the seller approves it, so the
copilot and the buttons can never disagree about what a change does.
"""

import hashlib
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.orm import Session

from kita.models import (
    Channel,
    EvalCandidate,
    ExceptionRow,
    Listing,
    ListingProductMatch,
    Product,
    ShareLink,
)
from kita.money import format_php


class ActionError(Exception):
    """A change that can't be made in the current state; `status` is the HTTP status to use."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


# ---- executors ----------------------------------------------------------------------------

def resolve_exception(
    db: Session, exception_id: UUID, status: Literal["resolved", "ignored"], note: str = ""
) -> ExceptionRow:
    row = db.get(ExceptionRow, exception_id)
    if row is None:
        raise ActionError(404, "exception not found")
    if row.status != "open":
        raise ActionError(409, f"this exception is already {row.status}")
    row.status = status
    row.resolution_note = note.strip()[:1000] or None
    row.resolved_at = datetime.now(UTC)
    db.flush()
    return row


def decide_match(db: Session, match_id: UUID, product_id: UUID | None) -> ListingProductMatch:
    m = db.get(ListingProductMatch, match_id)
    if m is None:
        raise ActionError(404, "match not found")
    if product_id is not None and db.get(Product, product_id) is None:
        raise ActionError(422, "unknown product")
    if product_id != m.product_id:
        # A correction is a useful eval case for the matcher.
        db.add(EvalCandidate(seller_id=m.seller_id, source="matching", ref_id=m.id, payload={
            "listing_id": str(m.listing_id), "proposed": str(m.product_id),
            "decided": str(product_id), "method": m.method, "candidates": m.candidates}))
    m.product_id = product_id
    m.status = "confirmed" if product_id else "rejected"
    m.method, m.confidence, m.reason = "human", 1.0, "decided by the seller"
    db.flush()
    return m


def create_share_link(
    db: Session, seller_id: UUID, label: str, months: int = 6, days: int = 30,
    include_forecast: bool = True,
) -> tuple[ShareLink, str]:
    """Returns the link and its raw token. The token is never stored, only its hash."""
    raw = secrets.token_urlsafe(32)
    link = ShareLink(token_hash=hashlib.sha256(raw.encode()).digest(), seller_id=seller_id,
                     label=label.strip(), months=months, include_forecast=include_forecast,
                     expires_at=datetime.now(UTC) + timedelta(days=days))
    db.add(link)
    db.flush()
    return link, raw


def rerun_reconciliation(db: Session, seller_id: UUID) -> dict[str, Any]:
    from kita.domain.reconciliation import run_reconciliation

    s = run_reconciliation(db, seller_id)
    return {"created": s.created, "still_open": s.still_open, "auto_resolved": s.auto_resolved,
            "matched_deposits": s.matched_deposits}


# ---- proposals ----------------------------------------------------------------------------

class ResolveArgs(BaseModel):
    exception_id: UUID
    status: Literal["resolved", "ignored"]
    note: str = Field(default="", max_length=500)


class MatchArgs(BaseModel):
    match_id: UUID
    product_id: UUID | None


class ShareArgs(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    months: int = Field(default=6, ge=3, le=12)
    days: Literal[7, 30, 90] = 30
    include_forecast: bool = True


class NoArgs(BaseModel):
    pass


@dataclass(frozen=True)
class ProposalKind:
    args: type[BaseModel]
    # Ref prefixes of ids in the args that must have come from a tool result.
    ref_fields: dict[str, str]
    describe: Callable[[Session, Any], str]
    description: str


def _describe_resolve(db: Session, a: ResolveArgs) -> str:
    row = db.get(ExceptionRow, a.exception_id)
    if row is None:
        raise ActionError(404, "exception not found")
    if row.status != "open":
        raise ActionError(409, f"this exception is already {row.status}")
    verb = "Mark as resolved" if a.status == "resolved" else "Ignore"
    amount = f" ({format_php(row.amount_centavos)})" if row.amount_centavos else ""
    note = f', note "{a.note.strip()}"' if a.note.strip() else ""
    return f'{verb}: "{row.title}"{amount}{note}.'


def _describe_match(db: Session, a: MatchArgs) -> str:
    m = db.get(ListingProductMatch, a.match_id)
    if m is None:
        raise ActionError(404, "match not found")
    listing = db.get(Listing, m.listing_id)
    channel = db.get(Channel, listing.channel_id) if listing else None
    where = f"{channel.display_name} listing" if channel else "Listing"
    title = listing.title if listing else "?"
    if a.product_id is None:
        return f'Mark {where} "{title}" as not matching any product.'
    product = db.get(Product, a.product_id)
    if product is None:
        raise ActionError(422, "unknown product")
    return f'Confirm {where} "{title}" is the product "{product.name}".'


def _describe_share(db: Session, a: ShareArgs) -> str:
    forecast = "with" if a.include_forecast else "without"
    return (f'Create a lender link "{a.label.strip()}" showing {a.months} months of verified '
            f"cash {forecast} the forecast, expiring in {a.days} days. You'll see the link once.")


def _describe_rerun(db: Session, a: NoArgs) -> str:
    return "Re-run reconciliation on your ledger now."


PROPOSAL_KINDS: dict[str, ProposalKind] = {
    "resolve_exception": ProposalKind(
        ResolveArgs, {"exception_id": "exception"}, _describe_resolve,
        "mark an open exception resolved or ignored. Args: {exception_id, status: "
        "resolved|ignored, note}"),
    "decide_match": ProposalKind(
        MatchArgs, {"match_id": "match"}, _describe_match,
        "confirm a proposed listing-to-product match, or reject it with product_id null. "
        "Args: {match_id, product_id}"),
    "create_share_link": ProposalKind(
        ShareArgs, {}, _describe_share,
        "a lender share link. Args: {label, months 3-12, days 7|30|90, include_forecast}"),
    "rerun_reconciliation": ProposalKind(
        NoArgs, {}, _describe_rerun, "check payouts and deposits again. Args: {}"),
}

MAX_PROPOSALS = 3
PROPOSAL_TTL = timedelta(hours=24)


@dataclass
class ProposalDraft:
    kind: str
    args: dict[str, Any]
    summary: str
    reason: str


def draft_proposal(
    db: Session, kind: str, raw_args: dict[str, Any], reason: str, seen_refs: set[str]
) -> ProposalDraft:
    """Validate a proposed change without making it. Raises ActionError with a reason the model
    can read and correct."""
    spec = PROPOSAL_KINDS.get(kind)
    if spec is None:
        raise ActionError(422, f"unknown action {kind!r}; allowed: {sorted(PROPOSAL_KINDS)}")
    try:
        args = spec.args.model_validate(raw_args)
    except ValidationError as exc:
        raise ActionError(422, f"bad arguments for {kind}: {exc.errors()[0]['msg']}") from exc
    for field_name, prefix in spec.ref_fields.items():
        ref = f"{prefix}:{getattr(args, field_name)}"
        if ref not in seen_refs:
            raise ActionError(422, f"{ref} didn't come from a tool result in this answer; look "
                                   "it up with a tool first")
    summary = spec.describe(db, args)
    return ProposalDraft(kind, args.model_dump(mode="json"), summary, reason.strip()[:500])


def execute(db: Session, seller_id: UUID, kind: str, raw_args: dict[str, Any]) -> dict[str, Any]:
    """Run an approved proposal. Returns a JSON-safe result; a share link's raw token comes back
    under `token` for the caller to show once and must not be stored."""
    spec = PROPOSAL_KINDS.get(kind)
    if spec is None:
        raise ActionError(422, f"unknown action {kind!r}")
    args = spec.args.model_validate(raw_args)
    if isinstance(args, ResolveArgs):
        row = resolve_exception(db, args.exception_id, args.status, args.note)
        return {"exception_id": str(row.id), "status": row.status}
    if isinstance(args, MatchArgs):
        m = decide_match(db, args.match_id, args.product_id)
        return {"match_id": str(m.id), "status": m.status}
    if isinstance(args, ShareArgs):
        link, raw = create_share_link(db, seller_id, args.label, args.months, args.days,
                                      args.include_forecast)
        return {"share_link_id": str(link.id), "token": raw}
    return rerun_reconciliation(db, seller_id)
