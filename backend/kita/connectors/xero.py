"""Xero: OAuth 2.0 connection, draft monthly summary journals, and bank transactions.

Docs: https://developer.xero.com/documentation/guides/oauth2/auth-flow and
https://developer.xero.com/documentation/api/accounting/manualjournals .
"""

import hashlib
import hmac
import re
import secrets
from datetime import UTC, date, datetime, timedelta
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx

from kita.api.schemas import OverviewOut
from kita.config import get_settings
from kita.connectors.base import ConnectorError, request

AUTHORIZE = "https://login.xero.com/identity/connect/authorize"
TOKEN = "https://identity.xero.com/connect/token"
CONNECTIONS = "https://api.xero.com/connections"
API = "https://api.xero.com/api.xro/2.0"
DEFAULT_ACCOUNTS = {
    "sales": "200", "discounts": "200", "fees": "404", "shipping": "425", "refunds": "200",
    "withholding": "820", "clearing": "610",
}


def sign_state(seller_id: UUID, nonce: str | None = None) -> str:
    nonce = nonce or secrets.token_urlsafe(12)
    mac = hmac.new(get_settings().secret_key.encode(), f"{seller_id}.{nonce}".encode(),
                   hashlib.sha256).hexdigest()[:32]
    return f"{seller_id}.{nonce}.{mac}"


def check_state(state: str, seller_id: UUID) -> bool:
    try:
        sid, nonce, _ = state.split(".")
    except ValueError:
        return False
    return sid == str(seller_id) and hmac.compare_digest(sign_state(seller_id, nonce), state)


def authorize_url(seller_id: UUID) -> str:
    s = get_settings()
    if not s.xero_client_id:
        raise ConnectorError("Xero isn't configured on this server (KITA_XERO_CLIENT_ID)")
    return AUTHORIZE + "?" + urlencode({
        "response_type": "code", "client_id": s.xero_client_id,
        "redirect_uri": s.xero_redirect_uri, "scope": s.xero_scopes,
        "state": sign_state(seller_id),
    })


def _token_request(data: dict[str, str], client: httpx.Client | None = None) -> dict[str, Any]:
    s = get_settings()
    c = client or httpx.Client(timeout=20)
    r = request(c, "POST", TOKEN, data=data, auth=(s.xero_client_id, s.xero_client_secret))
    body: dict[str, Any] = r.json()
    expires = datetime.now(UTC) + timedelta(seconds=int(body["expires_in"]))
    body["expires_at"] = expires.isoformat()
    return body


def exchange_code(code: str, client: httpx.Client | None = None) -> dict[str, Any]:
    tokens = _token_request({"grant_type": "authorization_code", "code": code,
                             "redirect_uri": get_settings().xero_redirect_uri}, client)
    c = client or httpx.Client(timeout=20)
    conns = request(c, "GET", CONNECTIONS,
                    headers={"Authorization": f"Bearer {tokens['access_token']}"}).json()
    if not conns:
        raise ConnectorError("no Xero organisation was authorised")
    return {"access_token": tokens["access_token"], "refresh_token": tokens["refresh_token"],
            "expires_at": tokens["expires_at"], "tenant_id": conns[0]["tenantId"],
            "tenant_name": conns[0].get("tenantName", "Xero"), "accounts": DEFAULT_ACCOUNTS}


class XeroClient:
    def __init__(self, creds: dict[str, Any], client: httpx.Client | None = None):
        self.creds = creds
        self.client = client or httpx.Client(timeout=30)
        self.refreshed = False

    def _auth(self) -> dict[str, str]:
        soon = datetime.now(UTC) + timedelta(minutes=2)
        if datetime.fromisoformat(self.creds["expires_at"]) < soon:
            t = _token_request({"grant_type": "refresh_token",
                                "refresh_token": self.creds["refresh_token"]}, self.client)
            self.creds.update(access_token=t["access_token"], refresh_token=t["refresh_token"],
                              expires_at=t["expires_at"])
            self.refreshed = True
        return {"Authorization": f"Bearer {self.creds['access_token']}",
                "xero-tenant-id": self.creds["tenant_id"], "Accept": "application/json"}

    def post_journal(self, journal: dict[str, Any]) -> str:
        r = request(self.client, "POST", f"{API}/ManualJournals", headers=self._auth(),
                    json={"ManualJournals": [journal]})
        return str(r.json()["ManualJournals"][0]["ManualJournalID"])

    def bank_transactions(self, since: date) -> list[dict[str, Any]]:
        where = f'Type=="RECEIVE"&&Date>=DateTime({since.year},{since.month},{since.day})'
        out: list[dict[str, Any]] = []
        for page in range(1, 21):
            r = request(self.client, "GET", f"{API}/BankTransactions", headers=self._auth(),
                        params={"where": where, "page": page})
            items = r.json().get("BankTransactions", [])
            out += items
            if len(items) < 100:
                break
        return out


def month_journal(o: OverviewOut, accounts: dict[str, str], label: str) -> dict[str, Any]:
    """A balanced draft journal for one month. Positive LineAmount = debit, negative = credit."""
    a = {**DEFAULT_ACCOUNTS, **accounts}

    def line(amount: int, account: str, description: str) -> dict[str, Any]:
        return {"LineAmount": round(amount / 100, 2), "AccountCode": a[account],
                "Description": description}

    lines = [
        line(-o.gross_sales, "sales", f"{label}: gross sales"),
        line(-o.seller_vouchers, "discounts", f"{label}: seller-funded vouchers"),
        line(-(o.commission + o.fees), "fees", f"{label}: marketplace commission and fees"),
        line(-o.shipping, "shipping", f"{label}: shipping, net of rebates"),
        line(-o.refunds, "refunds", f"{label}: refunds"),
        line(-o.withholding, "withholding", f"{label}: creditable withholding tax (RR 16-2023)"),
        line(-o.other, "fees", f"{label}: other adjustments"),
    ]
    lines = [x for x in lines if x["LineAmount"]]
    total = round(sum(x["LineAmount"] for x in lines), 2)
    lines.append({"LineAmount": round(-total, 2), "AccountCode": a["clearing"],
                  "Description": f"{label}: net owed by marketplaces"})
    last = date(int(o.month[:4]), int(o.month[5:]), 1)
    end = (last.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return {"Narration": f"Kita summary for {label}", "Date": end.isoformat(),
            "Status": "DRAFT", "LineAmountTypes": "NoTax", "JournalLines": lines}


_XERO_DATE = re.compile(r"/Date\((\d+)")


def parse_xero_date(value: str) -> date:
    m = _XERO_DATE.search(value)
    if m:
        return datetime.fromtimestamp(int(m[1]) / 1000, tz=UTC).date()
    return date.fromisoformat(value[:10])
