from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert

from kita.auth.deps import CurrentUser, SellerDB
from kita.connectors.base import ConnectorError, RetryableError
from kita.connectors.xero import (
    XeroClient,
    authorize_url,
    check_state,
    exchange_code,
    month_journal,
    parse_xero_date,
)
from kita.crypto import CredentialsUnavailable, decrypt, encrypt
from kita.domain.overview import month_overview
from kita.models import BankTransaction, Channel
from kita.timeutil import manila_today

router = APIRouter(prefix="/xero", tags=["xero"])


class JournalIn(BaseModel):
    month: str  # YYYY-MM


def _channel(db: SellerDB) -> tuple[Channel, XeroClient]:
    ch = db.scalar(select(Channel).where(Channel.kind == "xero", Channel.credentials.is_not(None)))
    if ch is None or ch.credentials is None:
        raise HTTPException(404, "connect Xero first")
    return ch, XeroClient(decrypt(ch.credentials))


def _save_tokens(ch: Channel, client: XeroClient) -> None:
    if client.refreshed:
        ch.credentials = encrypt(client.creds)


@router.get("/connect")
def connect(user: CurrentUser) -> dict[str, str]:
    if user.is_demo:
        raise HTTPException(403, "the demo can't connect Xero; sign up to try this")
    try:
        return {"url": authorize_url(user.seller_id)}
    except ConnectorError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/callback")
def callback(db: SellerDB, user: CurrentUser, code: str = "", state: str = "",
             error: str | None = None) -> RedirectResponse:
    if error or not code or not check_state(state, user.seller_id):
        return RedirectResponse("/channels?xero=failed", status_code=303)
    try:
        creds = exchange_code(code)
        secret = encrypt(creds)
    except (ConnectorError, RetryableError, CredentialsUnavailable):
        return RedirectResponse("/channels?xero=failed", status_code=303)
    ch = db.scalar(select(Channel).where(Channel.kind == "xero"))
    if ch is None:
        ch = Channel(seller_id=user.seller_id, kind="xero",
                     display_name=f"Xero: {creds['tenant_name']}")
        db.add(ch)
    ch.credentials = secret
    db.flush()
    return RedirectResponse("/channels?xero=connected", status_code=303)


@router.post("/journals")
def push_journal(db: SellerDB, body: JournalIn) -> dict[str, str]:
    ch, client = _channel(db)
    try:
        first = date(int(body.month[:4]), int(body.month[5:7]), 1)
    except (ValueError, IndexError) as exc:
        raise HTTPException(422, "month must look like YYYY-MM") from exc
    journal = month_journal(month_overview(db, first), decrypt(ch.credentials or "").get(
        "accounts", {}), f"{first:%B %Y}")
    try:
        journal_id = client.post_journal(journal)
    except (ConnectorError, RetryableError) as exc:
        raise HTTPException(502, f"Xero: {exc}") from exc
    _save_tokens(ch, client)
    return {"journal_id": journal_id, "status": "DRAFT"}


def _centavos(value: Any) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_UP))


def usable(t: dict[str, Any]) -> bool:
    """Money that really came in, in pesos. Xero also lists transactions that were deleted."""
    return bool(t.get("Status", "AUTHORISED") == "AUTHORISED"
                and t.get("CurrencyCode", "PHP") == "PHP")


@router.post("/bank-sync")
def bank_sync(db: SellerDB, user: CurrentUser) -> dict[str, int]:
    ch, client = _channel(db)
    since = manila_today() - timedelta(days=120)
    try:
        items = client.bank_transactions(since)
    except (ConnectorError, RetryableError) as exc:
        raise HTTPException(502, f"Xero: {exc}") from exc
    _save_tokens(ch, client)
    created = 0
    for t in items:
        if not usable(t):
            continue
        ref = t.get("Reference") or ""
        words = ref or (t.get("Contact") or {}).get("Name") or "Xero"
        r = db.execute(pg_insert(BankTransaction).values(
            seller_id=user.seller_id, account="bank", posted_on=parse_xero_date(t["Date"]),
            amount_centavos=_centavos(t["Total"]),
            description=words[:300], reference=ref[:120] or None,
            external_key=f"xero:{t['BankTransactionID']}",
        ).on_conflict_do_nothing(index_elements=["seller_id", "account", "external_key"])
            .returning(BankTransaction.id))
        created += r.scalar() is not None
    return {"fetched": len(items), "created": created}


