"""Xendit transactions (payments in, with fees), read-only.

Docs: https://developers.xendit.co/api-reference/#list-transactions — `GET /transactions`,
Basic auth with the secret key, cursor `after_id`, returns `has_more`. Amounts are pesos.
"""

from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx

from kita.connectors.base import Batch, NEvent, NOrder, Page, request, require_php
from kita.timeutil import manila_date

BASE = "https://api.xendit.co"


def centavos(value: Any) -> int:
    return int((Decimal(str(value)) * 100).to_integral_value(ROUND_HALF_UP))


class XenditConnector:
    kind = "xendit"

    def __init__(self, secret_key: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(auth=(secret_key, ""), timeout=20)

    def fetch(self, cursor: dict[str, Any]) -> Page:
        params: dict[str, Any] = {"limit": 50, "types": "PAYMENT", "statuses": "SUCCESS"}
        if cursor.get("after_id"):
            params["after_id"] = cursor["after_id"]
        body = request(self.client, "GET", f"{BASE}/transactions", params=params).json()
        items = body.get("data", [])
        last = items[-1]["id"] if items else cursor.get("after_id")
        return Page(items, {"after_id": last}, bool(body.get("has_more")))

    def normalize(self, items: list[dict[str, Any]]) -> Batch:
        batch = Batch()
        for t in items:
            require_php(t.get("currency"))
            when = datetime.fromisoformat(t["created"].replace("Z", "+00:00"))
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
