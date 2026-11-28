"""PayMongo (website card and e-wallet payments, and payouts), read-only, test or live keys.

Docs: https://developers.paymongo.com/reference — list endpoints are cursor-paginated with
`limit`, `after`/`before` and return `has_more`. Amounts are integer centavos.
"""

from datetime import UTC, datetime
from typing import Any

import httpx

from kita.connectors.base import Batch, NEvent, NOrder, NPayout, Page, request

BASE = "https://api.paymongo.com/v1"


class PayMongoConnector:
    kind = "paymongo"

    def __init__(self, secret_key: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(auth=(secret_key, ""), timeout=20)

    def fetch(self, cursor: dict[str, Any]) -> Page:
        stage = cursor.get("stage", "payments")
        params: dict[str, Any] = {"limit": 100}
        if cursor.get("after"):
            params["after"] = cursor["after"]
        body = request(self.client, "GET", f"{BASE}/{stage}", params=params).json()
        items = [{**i, "_stage": stage} for i in body.get("data", [])]
        has_more = bool(body.get("has_more"))
        last = items[-1]["id"] if items else cursor.get("after")
        if has_more:
            return Page(items, {"stage": stage, "after": last,
                                "seen": cursor.get("seen", {})}, True)
        # This stage is done: remember where it ended, then move to payouts once.
        seen = {**cursor.get("seen", {}), stage: last}
        if stage == "payments":
            return Page(items, {"stage": "payouts", "after": seen.get("payouts"), "seen": seen},
                        True)
        return Page(items, {"stage": "payments", "after": seen.get("payments"), "seen": seen},
                    False)

    def normalize(self, items: list[dict[str, Any]]) -> Batch:
        batch = Batch()
        for item in items:
            a = item.get("attributes", {})
            if item["_stage"] == "payments":
                if a.get("status") != "paid":
                    continue
                paid = datetime.fromtimestamp(a.get("paid_at") or a["created_at"], tz=UTC)
                ref = a.get("external_reference_number") or item["id"]
                source = (a.get("source") or {}).get("type", "card")
                method = "card" if source == "card" else "ewallet"
                batch.orders.append(NOrder(ref, paid, "completed", method, int(a["amount"])))
                batch.events.append(NEvent(f"{ref}:sale", ref, None, "sale", int(a["amount"]),
                                           paid.date()))
                fee = int(a.get("fee") or 0)
                if fee:
                    batch.events.append(NEvent(f"{ref}:transaction_fee", ref, None,
                                               "transaction_fee", -fee, paid.date()))
            else:
                when = datetime.fromtimestamp(a.get("paid_at") or a["created_at"], tz=UTC)
                amount = int(a.get("net_amount") or a["amount"])
                ref = a.get("reference_number") or item["id"]
                batch.payouts.append(NPayout(item["id"], when.date(), amount, "bank", ref))
        return batch
