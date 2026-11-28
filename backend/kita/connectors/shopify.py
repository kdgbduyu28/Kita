"""Shopify orders through the Admin GraphQL API (a dev store with a custom app token).

Docs: https://shopify.dev/docs/api/admin-graphql — `orders(first, after, query)` with
`pageInfo { hasNextPage endCursor }`; filter `updated_at:>=` for incremental syncs.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any

import httpx

from kita.connectors.base import Batch, ConnectorError, NOrder, Page, request

API_VERSION = "2025-10"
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
    return int((Decimal(value) * 100).to_integral_value())


class ShopifyConnector:
    kind = "shopify"

    def __init__(self, shop: str, token: str, client: httpx.Client | None = None):
        if not shop.endswith(".myshopify.com"):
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
            if o.get("cancelledAt"):
                status = "cancelled"
            elif o.get("displayFinancialStatus") in ("REFUNDED",):
                status = "returned"
            else:
                status = "completed"
            lines = [
                (li.get("sku") or "", li["title"], int(li["quantity"]),
                 centavos(li["originalUnitPriceSet"]["shopMoney"]["amount"]))
                for li in o["lineItems"]["nodes"]
            ]
            batch.orders.append(NOrder(
                o["name"].lstrip("#"),
                datetime.fromisoformat(o["createdAt"].replace("Z", "+00:00")),
                status, "card", centavos(o["totalPriceSet"]["shopMoney"]["amount"]), lines,
            ))
        return batch
