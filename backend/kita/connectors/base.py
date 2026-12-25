"""What every connector provides, and the shared HTTP helper with retries."""

import time
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Protocol

import httpx


class ConnectorError(Exception):
    """Permanent: bad credentials, bad request. Not retried."""


class RetryableError(Exception):
    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class Page:
    items: list[dict[str, Any]]
    next_cursor: dict[str, Any]
    has_more: bool


@dataclass
class NOrder:
    external_id: str
    placed_at: datetime
    status: str
    payment_method: str
    gross_centavos: int
    lines: list[tuple[str, str, int, int]] = field(default_factory=list)  # sku, title, qty, unit


@dataclass
class NEvent:
    external_key: str
    order_external_id: str | None
    payout_external_id: str | None
    type: str
    amount_centavos: int
    occurred_on: date


@dataclass
class NPayout:
    external_id: str
    paid_on: date
    amount_centavos: int
    destination: str
    reference: str


@dataclass
class NPart:
    """One ledger event of a settled transaction. `key` is unique within the transaction."""

    key: str
    type: str
    amount_centavos: int
    fields: dict[str, int] = field(default_factory=dict)  # the platform's own line names
    detail: str | None = None  # shown next to the type, for lines without a category


@dataclass
class NSettlement:
    """One settled marketplace transaction, which a report import may already have recorded."""

    transaction_id: str
    ref: str  # what the platform's report shows as the order or adjustment number
    order_external_id: str | None
    settled_on: date
    net_centavos: int
    statement_id: str
    payout_external_id: str | None
    parts: list[NPart] = field(default_factory=list)


@dataclass
class Batch:
    orders: list[NOrder] = field(default_factory=list)
    events: list[NEvent] = field(default_factory=list)
    payouts: list[NPayout] = field(default_factory=list)
    settlements: list[NSettlement] = field(default_factory=list)


class Connector(Protocol):
    kind: str

    def fetch(self, cursor: dict[str, Any]) -> Page: ...

    def normalize(self, items: list[dict[str, Any]]) -> Batch: ...


def require_php(currency: str | None) -> None:
    """Kita's ledger is in pesos; another currency's amounts must not be added to it."""
    if currency and currency.upper() != "PHP":
        raise ConnectorError(f"this account has amounts in {currency}; Kita only records pesos")


def request(
    client: httpx.Client, method: str, url: str, *, retries: list[int] | None = None, **kw: Any
) -> httpx.Response:
    """One HTTP call; 429 and 5xx raise RetryableError (with Retry-After), 4xx ConnectorError."""
    try:
        r = client.request(method, url, **kw)
    except httpx.TransportError as exc:
        raise RetryableError(f"network error: {exc}") from exc
    if r.status_code == 429 or r.status_code >= 500:
        after = r.headers.get("retry-after")
        wait = float(after) if after and after.isdigit() else None
        raise RetryableError(f"HTTP {r.status_code}", wait)
    if r.status_code in (401, 403):
        raise ConnectorError("the credentials were rejected; reconnect this channel")
    if r.status_code >= 400:
        raise ConnectorError(f"HTTP {r.status_code}: {r.text[:200]}")
    return r


def with_retries(fn: Any, *, attempts: int = 4, base: float = 1.0, sleep: Any = time.sleep) -> Any:
    """Call fn(), retrying RetryableError with exponential backoff. Returns (result, retries)."""
    for n in range(attempts):
        try:
            return fn(), n
        except RetryableError as exc:
            if n == attempts - 1:
                raise
            sleep(exc.retry_after if exc.retry_after is not None else base * 2**n)
    raise AssertionError("unreachable")
