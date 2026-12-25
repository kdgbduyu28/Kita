"""PayMongo (website card and e-wallet payments, and payouts), read-only, test or live keys.

Docs: https://developers.paymongo.com/reference — list endpoints are cursor-paginated with
`limit`, `after`/`before`. Payments return `has_more`, payouts `pagination.next_cursor`. Amounts
are integer centavos.
"""

from datetime import UTC, datetime
from typing import Any

import httpx

from kita.connectors.base import Batch, NEvent, NOrder, NPayout, Page, request, require_php
from kita.connectors.paging import DAY, advance
from kita.timeutil import manila_date

BASE = "https://api.paymongo.com/v1"
# How far back each read goes again: a payout is listed days before it is deposited.
OVERLAP = {"payments": 7 * DAY, "payouts": 45 * DAY}


class PayMongoConnector:
    kind = "paymongo"

    def __init__(self, secret_key: str, client: httpx.Client | None = None):
        self.client = client or httpx.Client(auth=(secret_key, ""), timeout=20)

    def fetch(self, cursor: dict[str, Any]) -> Page:
        if cursor.get("v") != 2:  # older cursors could stop short of new payments
            cursor = {"v": 2}
        stage = cursor.get("stage", "payments")
        params: dict[str, Any] = {"limit": 100}
        if stage == "payouts":
            params |= {"sort_by": "created_at", "order": "desc"}
        state = cursor.get(stage, {})
        if state.get("next") or state.get("after"):
            params["after"] = state.get("next") or state["after"]
        body = request(self.client, "GET", f"{BASE}/{stage}", params=params).json()
        items = [{**i, "_stage": stage} for i in body.get("data", [])]
        following = (body.get("pagination") or {}).get("next_cursor")
        state, done = advance(
            state, [(i["id"], int(i["attributes"]["created_at"])) for i in items],
            bool(body.get("has_more") or following), OVERLAP[stage])
        state.pop("next", None)
        if following and not done:
            state["next"] = following
        after = {**cursor, stage: state}
        if not done:
            return Page(items, {**after, "stage": stage}, True)
        # Payments first, then payouts once.
        if stage == "payments":
            return Page(items, {**after, "stage": "payouts"}, True)
        return Page(items, {**after, "stage": "payments"}, False)

    def normalize(self, items: list[dict[str, Any]]) -> Batch:
        batch = Batch()
        for item in items:
            a = item.get("attributes", {})
            require_php(a.get("currency"))
            if item["_stage"] == "payments":
                if a.get("status") != "paid":
                    continue
                paid = datetime.fromtimestamp(a.get("paid_at") or a["created_at"], tz=UTC)
                ref = a.get("external_reference_number") or item["id"]
                source = (a.get("source") or {}).get("type", "card")
                method = "card" if source == "card" else "ewallet"
                amount, day = int(a["amount"]), manila_date(paid)
                batch.orders.append(NOrder(ref, paid, "completed", method, amount))
                # Keyed by payment: two payments can carry the same order reference.
                batch.events.append(NEvent(f"{item['id']}:sale", ref, None, "sale", amount, day))
                net = a.get("net_amount")
                fee = (amount - int(net) if net is not None
                       else int(a.get("fee") or 0) + int(a.get("foreign_fee") or 0))
                if fee:
                    batch.events.append(NEvent(f"{item['id']}:transaction_fee", ref, None,
                                               "transaction_fee", -fee, day))
            else:
                # Pending, held, returned and cancelled payouts haven't reached the seller.
                if a.get("status", "deposited") != "deposited":
                    continue
                when = datetime.fromtimestamp(
                    a.get("paid_at") or a.get("status_updated_at") or a["created_at"], tz=UTC)
                net = a.get("net_amount")
                amount = int(a["amount"] if net is None else net)
                transfer = a.get("last_payout_transfer") or {}
                ref = a.get("reference_number") or transfer.get("reference_number") or item["id"]
                batch.payouts.append(NPayout(item["id"], manila_date(when), amount, "bank", ref))
        return batch
