"""An in-memory TikTok Shop with invented data, shaped from the public API reference.

It checks every request's signature and token, rotates refresh tokens, and pages its lists.
"""

import json
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl

import httpx

from kita.connectors.tiktok import sign

KEY, SECRET, SERVICE = "fake-key", "fake-app-secret", "fake-service"
DAY = 86_400
TODAY = int(time.time()) // DAY * DAY


def statement(sid: str, days_ago: int, payment: str = "", status: str = "PAID") -> dict[str, Any]:
    return {"id": sid, "statement_time": TODAY - days_ago * DAY, "currency": "PHP",
            "payment_status": status, "payment_id": payment}


def order_txn(tid: str, order: str, net: str, *, revenue: dict[str, str] | None = None,
              shipping: dict[str, str] | None = None, fee: dict[str, str] | None = None,
              tax: dict[str, str] | None = None) -> dict[str, Any]:
    return {"id": tid, "type": "ORDER", "order_id": order, "order_create_time": TODAY - 20 * DAY,
            "settlement_amount": net, "adjustment_amount": "0",
            "revenue_breakdown": revenue or {},
            "shipping_cost_breakdown": {**(shipping or {}), "supplementary_component": {"x": "9"}},
            "fee_tax_breakdown": {"fee": fee or {}, "tax": tax or {}},
            "supplementary_component": {"customer_payment_amount": "999"}}


def sale_txn(tid: str = "T1", order: str = "5760001") -> dict[str, Any]:
    """₱1,000 sale, ₱100 voucher, ₱60 commission, ₱30 transaction fee: ₱810 net."""
    return order_txn(tid, order, "810.00",
                     revenue={"subtotal_before_discount_amount": "1000.00",
                              "seller_discount_amount": "-100"},
                     fee={"platform_commission_amount": "-60", "transaction_fee_amount": "-30.00"})


@dataclass
class FakeTikTok:
    statements: list[dict[str, Any]] = field(default_factory=list)
    transactions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    payments: list[dict[str, Any]] = field(default_factory=list)
    shops: list[dict[str, Any]] = field(default_factory=lambda: [
        {"id": "700", "name": "Invented Shop", "region": "PH", "cipher": "PH_cipher"}])
    access: str = "access-0"
    refresh: str = "refresh-0"
    refreshes: int = 0
    refresh_delay: float = 0
    page_size: int = 100
    scopes: list[str] = field(default_factory=lambda: ["seller.finance.info"])
    queued: list[httpx.Response] = field(default_factory=list)  # sent before real answers
    requests: list[httpx.Request] = field(default_factory=list)

    @property
    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handle))

    def add(self, st: dict[str, Any], *txns: dict[str, Any]) -> None:
        self.statements.append(st)
        self.transactions[st["id"]] = list(txns)

    def pay(self, pid: str, value: str, days_ago: int, status: str = "PAID") -> None:
        when = TODAY - days_ago * DAY
        self.payments.append({"id": pid, "status": status, "create_time": when, "paid_time": when,
                              "amount": {"value": value, "currency": "PHP"},
                              "bank_account": "*****1234"})

    def paths(self, part: str) -> list[httpx.Request]:
        return [r for r in self.requests if part in r.url.path]

    @staticmethod
    def error(code: int, status: int = 200, message: str = "", **headers: str) -> httpx.Response:
        return httpx.Response(status, headers=headers, json={
            "code": code, "message": message, "request_id": "REQ1", "data": None})

    def handle(self, r: httpx.Request) -> httpx.Response:
        self.requests.append(r)
        q = dict(parse_qsl(r.url.query.decode(), keep_blank_values=True))
        if r.url.host == "auth.tiktok-shops.com":
            return self._token(r.url.path, q)
        assert r.url.host == "open-api.tiktokglobalshop.com"
        if self.queued:
            return self.queued.pop(0)
        if q["app_key"] != KEY or q["sign"] != sign(r.url.path, q, SECRET):
            return self.error(106001, 401)
        assert abs(int(q["timestamp"]) - time.time()) < 300
        assert "access_token" not in q
        if r.headers["x-tts-access-token"] != self.access:
            return self.error(105002, 401)
        path = r.url.path
        if path.endswith("/shops"):
            return self._ok({"shops": self.shops})
        assert q["shop_cipher"] == "PH_cipher"
        if path.endswith("/statements"):
            lo, hi = int(q["statement_time_ge"]), int(q["statement_time_lt"])
            return self._page("statements", [
                s for s in self.statements if lo <= s["statement_time"] < hi], q)
        if path.endswith("/statement_transactions"):
            return self._page("transactions", self.transactions[path.split("/")[-2]], q,
                              currency="PHP")
        if path.endswith("/payments"):
            lo, hi = int(q["create_time_ge"]), int(q["create_time_lt"])
            return self._page("payments", [
                p for p in self.payments if lo <= p["create_time"] < hi], q)
        raise AssertionError(f"unexpected path {path}")

    def _token(self, path: str, q: dict[str, str]) -> httpx.Response:
        assert q["app_key"] == KEY and q["app_secret"] == SECRET
        if path.endswith("/get"):
            assert q["grant_type"] == "authorized_code"
            if q["auth_code"] != "good-code":
                return self.error(36004004)
        else:
            assert q["grant_type"] == "refresh_token"
            time.sleep(self.refresh_delay)
            if q["refresh_token"] != self.refresh:
                return self.error(36004005)
            self.refreshes += 1
            self.access = f"access-{self.refreshes}"
            self.refresh = f"refresh-{self.refreshes}"
        now = int(time.time())
        return self._ok({
            "access_token": self.access, "access_token_expire_in": now + 7 * DAY,
            "refresh_token": self.refresh, "refresh_token_expire_in": now + 365 * DAY,
            "user_type": 0, "granted_scopes": self.scopes, "seller_name": "Invented Seller"})

    def _page(self, name: str, items: list[dict[str, Any]], q: dict[str, str],
              **extra: str) -> httpx.Response:
        start = int(q.get("page_token") or 0)
        end = start + self.page_size
        return self._ok({name: items[start:end], **extra,
                         "next_page_token": str(end) if end < len(items) else ""})

    @staticmethod
    def _ok(data: dict[str, Any]) -> httpx.Response:
        return httpx.Response(200, content=json.dumps(
            {"code": 0, "message": "Success", "request_id": "REQ0", "data": data}))
