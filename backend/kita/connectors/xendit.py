"""Xendit transactions (payments in, with fees), read-only.

Docs: https://developers.xendit.co/api-reference/#list-transactions — `GET /transactions`,
Basic auth with the secret key, cursor `after_id`, returns `has_more`. Amounts are pesos.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx

from kita.connectors.base import Batch, NEvent, NOrder, Page, request, require_php
from kita.connectors.paging import DAY, advance
from kita.timeutil import manila_date

BASE = "https://api.xendit.co"
OVERLAP = 7 * DAY  # a payment can be listed before it succeeds


def centavos(value: Any) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_UP))


def _created(t: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(t["created"].replace("Z", "+00:00"))


class XenditConnector:
    kind = "xendit"

    def __init__(self, secret_key: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(auth=(secret_key, ""), timeout=20)

    def fetch(self, cursor: dict[str, Any]) -> Page:
        if cursor.get("v") != 2:  # older cursors could stop short of new payments
            cursor = {"v": 2}
        params: dict[str, Any] = {"limit": 50, "types": "PAYMENT", "statuses": "SUCCESS"}
        if cursor.get("after"):
            params["after_id"] = cursor["after"]
        body = request(self.client, "GET", f"{BASE}/transactions", params=params).json()
        items = body.get("data", [])
        state, done = advance(
            cursor, [(t["id"], int(_created(t).timestamp())) for t in items],
            bool(body.get("has_more")), OVERLAP)
        return Page(items, {**state, "v": 2}, not done)

    def normalize(self, items: list[dict[str, Any]]) -> Batch:
        batch = Batch()
        for t in items:
            require_php(t.get("currency"))
            when = _created(t)
            ref = t.get("reference_id") or t["id"]
            amount = centavos(t["amount"])
            method = "card" if (t.get("channel_category") or "").upper() == "CARDS" else "ewallet"
            batch.orders.append(NOrder(ref, when, "completed", method, amount))
            # Keyed by transaction: two payments can carry the same order reference.
            day = manila_date(when)
            batch.events.append(NEvent(f"{t['id']}:sale", ref, None, "sale", amount, day))
            fee = t.get("fee") or {}
            total_fee = sum(centavos(fee.get(k) or 0) for k in ("xendit_fee", "value_added_tax"))
            if total_fee:
                batch.events.append(NEvent(f"{t['id']}:transaction_fee", ref, None,
                                           "transaction_fee", -total_fee, day))
        return batch
