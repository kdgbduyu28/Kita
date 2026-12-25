"""Shopify orders through the Admin GraphQL API (a dev store with a custom app token).

Docs: https://shopify.dev/docs/api/admin-graphql — `orders(first, after, query)` with
`pageInfo { hasNextPage endCursor }`; filter `updated_at:>=` for incremental syncs.
"""

import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import httpx

from kita.connectors.base import Batch, ConnectorError, NOrder, Page, request, require_php

API_VERSION = "2025-10"
# The token goes to this host, so nothing but a Shopify store may pass.
SHOP = re.compile(r"[a-z0-9][a-z0-9-]*\.myshopify\.com")
UNPAID = {"PENDING", "AUTHORIZED", "PARTIALLY_PAID"}
QUERY = """
query Orders($after: String, $q: String) {
  orders(first: 50, after: $after, query: $q, sortKey: UPDATED_AT) {
    pageInfo { hasNextPage endCursor }
    nodes {
      id name createdAt updatedAt displayFinancialStatus cancelledAt
      totalPriceSet { shopMoney { amount currencyCode } }
      lineItems(first: 50) {
        nodes { sku title quantity originalUnitPriceSet { shopMoney { amount } } }
      }
    }
  }
}
"""


def centavos(value: str) -> int:
    return int((Decimal(value) * 100).to_integral_value(ROUND_HALF_UP))


class ShopifyConnector:
    kind = "shopify"

    def __init__(self, shop: str, token: str, client: httpx.Client | None = None):
        if not SHOP.fullmatch(shop):
            raise ConnectorError("the shop must look like your-store.myshopify.com")
        self.url = f"https://{shop}/admin/api/{API_VERSION}/graphql.json"
        self.client = client or httpx.Client(headers={"X-Shopify-Access-Token": token}, timeout=30)

    def fetch(self, cursor: dict[str, Any]) -> Page:
        since = cursor.get("updated_since")
        body = request(self.client, "POST", self.url, json={
            "query": QUERY,
            "variables": {"after": cursor.get("after"),
                          "q": f"updated_at:>='{since}'" if since else None},
        }).json()
        if body.get("errors"):
            raise ConnectorError(f"Shopify: {body['errors'][0].get('message', 'query failed')}")
        orders = body["data"]["orders"]
        nodes = orders["nodes"]
        info = orders["pageInfo"]
        if info["hasNextPage"]:
            seen = max([cursor.get("max_updated") or since or ""] + [n["updatedAt"] for n in nodes])
            return Page(nodes, {"after": info["endCursor"], "updated_since": since,
                                "max_updated": seen}, True)
        newest = max([cursor.get("max_updated") or since or ""] + [n["updatedAt"] for n in nodes])
        return Page(nodes, {"after": None, "updated_since": newest or since}, False)

    def normalize(self, items: list[dict[str, Any]]) -> Batch:
        batch = Batch()
        for o in items:
            total = o["totalPriceSet"]["shopMoney"]
            require_php(total.get("currencyCode"))
            paid = o.get("displayFinancialStatus")
            if o.get("cancelledAt") or paid in ("VOIDED", "EXPIRED"):
                status = "cancelled"
            elif paid == "REFUNDED":
                status = "returned"
            elif paid in UNPAID:
                status = "in_transit"
            else:
                status = "completed"
            lines = [
                (li.get("sku") or "", li["title"], int(li["quantity"]),
                 centavos(li["originalUnitPriceSet"]["shopMoney"]["amount"]))
                for li in o["lineItems"]["nodes"] if int(li["quantity"]) > 0
            ]
            batch.orders.append(NOrder(
                o["name"].lstrip("#"),
                datetime.fromisoformat(o["createdAt"].replace("Z", "+00:00")),
                status, "card", centavos(total["amount"]), lines,
            ))
        return batch
