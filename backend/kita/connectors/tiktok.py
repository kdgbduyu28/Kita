"""TikTok Shop settlements: signed requests, statements, their transactions, and payments.

Read-only, through the seller's own custom app (scope `seller.finance.info`). Pages used, read
2026-12-25 on https://partner.tiktokshop.com/docv2/page/ :
  sign-your-api-request, authorization-overview-202407, get-authorized-shops-202309,
  get-statements-202309, get-transactions-by-statement-202501, get-payments-202605,
  common-errors, rate-limits.

UNVERIFIED (nothing here has met the real API). Every assumption the pages leave open is made in
the block marked ASSUMPTIONS below, and listed in docs/marketplace-apis.md.
"""

import hashlib
import hmac
import json
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from kita.connectors.base import (
    Batch,
    ConnectorError,
    NOrder,
    NPart,
    NPayout,
    NSettlement,
    Page,
    RetryableError,
)
from kita.timeutil import manila_date

# httpx logs every URL at INFO, and TikTok's token endpoints take the app secret in the URL.
for _name in ("httpx", "httpcore"):
    logging.getLogger(_name).setLevel(logging.WARNING)

API = "https://open-api.tiktokglobalshop.com"
SHOPS = "/authorization/202309/shops"
STATEMENTS = "/finance/202309/statements"
TRANSACTIONS = "/finance/202501/statements/{id}/statement_transactions"
PAYMENTS = "/finance/202605/payments"
CURRENCY = "PHP"

DAY = 86_400
BACKFILL_DAYS = 90  # how far back a first sync reads
OVERLAP_DAYS = 3  # every sync re-reads this much, for late changes
UNPAID_DAYS = 30  # a statement not paid yet keeps the window open this long
LONGEST_WAIT = 60  # seconds; a longer Retry-After ends the run and the job tries again later


# --- ASSUMPTIONS (UNVERIFIED) -------------------------------------------------------------

# Statement and payment states that won't change any more. The docs define PAID as transferred
# to the seller, but also say a payment in progress may be returned as SETTLED, so SETTLED
# counts as unfinished here. If Philippine shops only ever reach SETTLED, no payouts appear.
FINAL_STATUS = "PAID"


def settled_day(statement_time: int) -> date:
    """Statements are generated at 00:00 UTC "from the previous day", so they date from it."""
    return (datetime.fromtimestamp(statement_time, tz=UTC) - timedelta(days=1)).date()


def is_withholding(field: str) -> bool:
    """TikTok documents no field for the Philippines' RR 16-2023 withholding. A tax line whose
    name says "withheld" or "withholding" is taken as it; any other tax line stays visible as an
    adjustment under TikTok's own name. Correct this once a real Philippine statement is seen."""
    return "withh" in field


# The docs call each total "the sum of all amounts" in its breakdown, so amounts are taken as
# already signed (charges negative), although the sample values are inconsistent. Whatever the
# lines don't explain is booked as an adjustment, so an order always adds up to TikTok's net.
UNEXPLAINED = "difference_not_itemised"

# A before-tax view of affiliate_commission_amount: documented as not to be added again.
IGNORED = {"affiliate_commission_amount_before_pit", "supplementary_component"}

# --- end of assumptions -------------------------------------------------------------------


def _names(event_type: str, names: str) -> dict[str, str]:
    return {n: event_type for n in names.split()}


# TikTok's breakdown lines on Kita's ledger types. Anything not listed becomes its own
# "adjustment" event carrying TikTok's name, so a new fee is never dropped or hidden.
LINE_TYPES: dict[str, str] = {
    **_names("sale", "subtotal_before_discount_amount"),
    **_names("refund", "refund_subtotal_before_discount_amount"),
    **_names("seller_voucher", "seller_discount_amount seller_discount_refund_amount"),
    **_names("shipping_fee_charged", """
        actual_shipping_fee_amount customer_paid_shipping_fee_amount logistics_service_fee
        seller_self_shipping_service_fee_amount shipping_insurance_fee_amount
        signature_confirmation_fee_amount fuel_surcharge_fee_amount non_standard_weight_fee
        non_standard_dimension_fee failed_delivery_shipping_fee"""),
    **_names("shipping_subsidy", """
        shipping_fee_discount_amount failed_delivery_subsidy_amount free_return_subsidy_amount
        shipping_fee_guarantee_reimbursement tiktok_shop_shipping_incentive_amount"""),
    **_names("return_shipping", """
        return_shipping_fee_amount return_shipping_fee_paid_buyer_amount
        return_shipping_label_fee_amount buyer_fault_return_shipping_fee"""),
    **_names("commission", """
        platform_commission_amount referral_fee_amount dynamic_commission_amount"""),
    **_names("transaction_fee", "transaction_fee_amount credit_card_handling_fee_amount"),
    **_names("service_fee", """
        affiliate_commission_amount affiliate_partner_commission_amount
        affiliate_ads_commission_amount affiliate_commission_deposit affiliate_commission_release
        sfp_service_fee_amount sfp_plus_service_fee_amount live_specials_fee_amount
        bonus_cashback_service_fee_amount mall_service_fee_amount voucher_xtra_service_fee_amount
        flash_sales_service_fee_amount cofunded_promotion_service_fee_amount
        cofunded_creator_bonus_amount pre_order_service_fee_amount campaign_resource_fee
        smart_promotion_fee_amount gmv_max_ad_fee_amount gmv_max_coupon_fee
        seller_paylater_handling_fee_amount seller_growth_fee_amount
        shipping_fee_guarantee_service_fee refund_administration_fee_amount
        smart_shipping_fee_amount"""),
}


class ReconnectNeeded(ConnectorError):
    """Only the seller can fix this, by authorising the app again."""


class TokenRejected(ConnectorError):
    """The access token isn't accepted; renewing it may help."""


class RequestRejected(ConnectorError):
    """TikTok refused this one request."""


def sign(path: str, params: dict[str, str], secret: str, body: str = "") -> str:
    """HMAC-SHA256 of secret + path + sorted {key}{value} + body + secret, keyed by the secret."""
    joined = "".join(f"{k}{params[k]}" for k in sorted(params) if k not in ("sign", "access_token"))
    return hmac.new(secret.encode(), f"{secret}{path}{joined}{body}{secret}".encode(),
                    hashlib.sha256).hexdigest()


def send(client: httpx.Client, url: str, params: dict[str, str],
         headers: dict[str, str] | None = None) -> dict[str, Any]:
    """One GET, returning `data`. Errors carry TikTok's code and request id and nothing else:
    never the URL (it can hold secrets), TikTok's message or the response body."""
    try:
        r = client.get(url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise RetryableError(f"couldn't reach TikTok Shop ({type(exc).__name__})") from None
    try:
        body = json.loads(r.content, parse_float=Decimal)
    except ValueError:
        body = None
    if not isinstance(body, dict):
        body = {}
    code, message = body.get("code"), str(body.get("message") or "").lower()
    request_id = re.sub(r"[^A-Za-z0-9]", "", str(body.get("request_id") or ""))[:60]
    ref = f"HTTP {r.status_code}, code {code if isinstance(code, int) else 'none'}"
    if request_id:
        ref += f", request {request_id}"

    if r.status_code == 429 or code == 36009002:
        after = r.headers.get("retry-after", "")
        wait = float(after) if after.isdigit() else None
        if wait is not None and wait > LONGEST_WAIT:
            raise ConnectorError(f"TikTok Shop asked Kita to slow down; it will try later ({ref})")
        raise RetryableError(f"TikTok Shop is limiting requests ({ref})", wait)
    if r.status_code >= 500 or r.status_code == 408 or code in (36009003, 36009007):
        raise RetryableError(f"TikTok Shop had a temporary problem ({ref})")
    if code == 105005:
        raise ReconnectNeeded(
            f"Reconnect needed: the app may not read this shop's finance information ({ref})")
    if code in (105002, 101000) or r.status_code == 401 or (
        code == 36009004 and re.search(r"access[-_]token", message)
    ):
        raise TokenRejected(f"TikTok Shop didn't accept the access token ({ref})")
    if code == 106001 or (code == 36009004 and re.search(r"app_key|signature", message)):
        raise ConnectorError(f"TikTok Shop didn't accept this server's app key or secret ({ref})")
    if code == 36009033:
        raise ConnectorError(f"this server's address isn't on the TikTok app's IP list ({ref})")
    if r.status_code != 200 or code != 0:
        raise RequestRejected(f"TikTok Shop refused the request ({ref})")
    data = body.get("data")
    return data if isinstance(data, dict) else {}


def call(client: httpx.Client, app_key: str, app_secret: str, access_token: str, path: str,
         params: dict[str, str] | None = None) -> dict[str, Any]:
    query = {**(params or {}), "app_key": app_key, "timestamp": str(int(time.time()))}
    query["sign"] = sign(path, query, app_secret)
    return send(client, API + path, query,
                {"x-tts-access-token": access_token, "content-type": "application/json"})


def centavos(value: Any) -> int:
    """A decimal string as whole centavos. Fractions of a centavo are an error, not rounded."""
    if value is None or isinstance(value, bool) or isinstance(value, float):
        raise ConnectorError("TikTok Shop sent an amount Kita can't read")
    text = str(value).strip()
    if not text:
        return 0
    try:
        amount = Decimal(text) * 100
        if amount != amount.to_integral_value():
            raise ConnectorError("TikTok Shop sent an amount with fractions of a centavo")
        return int(amount)
    except (InvalidOperation, ValueError, OverflowError):
        raise ConnectorError("TikTok Shop sent an amount Kita can't read") from None


def _lines(txn: dict[str, Any]) -> list[tuple[str, int, bool]]:
    """(name, centavos, is tax) for every line that adds up to the order's settlement."""
    taxes = txn.get("fee_tax_breakdown") or {}
    out = []
    for group, tax in ((txn.get("revenue_breakdown"), False),
                       (txn.get("shipping_cost_breakdown"), False),
                       (taxes.get("fee"), False), (taxes.get("tax"), True)):
        for name, value in (group or {}).items():
            if name in IGNORED or value is None or isinstance(value, dict | list):
                continue
            out.append((str(name), centavos(value), tax))
    out.append(("adjustment_amount", centavos(txn.get("adjustment_amount") or "0"), False))
    return out


def _detail(field: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", field.lower().removesuffix("_amount")).strip()
    return f"TikTok: {words[:80] or 'unnamed'}"


def _adjustment(field: str, amount: int) -> NPart:
    return NPart(f"adjustment:{field[:80]}", "adjustment", amount, {field[:80]: amount},
                 _detail(field))


def order_parts(txn: dict[str, Any]) -> tuple[list[NPart], int]:
    """One part per ledger type (so one order never looks double-charged), one per unlisted line,
    and one for any difference from TikTok's own net."""
    net = centavos(txn["settlement_amount"])
    fields: dict[str, dict[str, int]] = {}
    unlisted: dict[str, int] = {}
    lines = [x for x in _lines(txn) if x[1]]
    for name, amount, tax in lines:
        kind = "withholding_tax" if tax and is_withholding(name) else LINE_TYPES.get(name)
        if kind:
            fields.setdefault(kind, {})[name] = amount
        else:
            unlisted[name] = unlisted.get(name, 0) + amount
    known = [NPart(k, k, sum(f.values()), f) for k, f in fields.items() if sum(f.values())]
    gap = net - sum(amount for _, amount, _ in lines)
    if gap:
        unlisted[UNEXPLAINED] = gap
    return known + [_adjustment(n, a) for n, a in unlisted.items() if a], net


def _at(value: Any) -> datetime | None:
    return datetime.fromtimestamp(int(value), tz=UTC) if value else None


class TikTokConnector:
    """Statements, then each one's transactions, then payments.

    The cursor holds the whole position, so an interrupted sync carries on where it stopped:
    `since`/`until` bound this pass, `queue` lists statements still to read, `open_since` is the
    oldest one not paid yet. A finished pass leaves only `shop_id` and the next `since`.
    """

    kind = "tiktok"

    def __init__(self, app_key: str, app_secret: str, creds: dict[str, Any],
                 client: httpx.Client | None = None, now: Callable[[], float] = time.time):
        self.app_key, self.app_secret, self.creds = app_key, app_secret, creds
        self.client = client or httpx.Client(timeout=30)
        self.now = now
        self.failure: Exception | None = None  # why the last fetch failed, for the caller
        self._resumed = True  # until a request works, a saved page token may be stale

    def _get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        params = {k: v for k, v in params.items() if v}
        return call(self.client, self.app_key, self.app_secret, self.creds["access_token"], path,
                    {**params, "shop_cipher": self.creds["shop_cipher"], "page_size": "100"})

    def fetch(self, cursor: dict[str, Any]) -> Page:
        self.failure = None
        try:
            try:
                page = self._fetch(cursor)
            except RequestRejected:
                if not (self._resumed and cursor.get("page")):
                    raise
                # A page token saved by an earlier run no longer works: read that list again.
                page = self._fetch({**cursor, "page": None})
            self._resumed = False
            return page
        except (ConnectorError, RetryableError) as exc:
            self.failure = exc
            raise
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            self.failure = ConnectorError(
                f"TikTok Shop's answer wasn't in the expected form ({type(exc).__name__})")
            raise self.failure from None

    def _fetch(self, cursor: dict[str, Any]) -> Page:
        now = int(self.now())
        c = {**cursor, "shop_id": self.creds["shop_id"]}
        c.setdefault("since", now - BACKFILL_DAYS * DAY)
        c.setdefault("until", now)
        stage = c.get("stage", "statements")
        if stage == "transactions":
            return self._transactions(c)
        if stage == "payments":
            return self._payments(c)
        return self._statements(c)

    @staticmethod
    def _next(data: dict[str, Any], current: str | None) -> str | None:
        token = data.get("next_page_token") or None
        if token and token == current:
            raise ConnectorError("TikTok Shop kept returning the same page")
        return token

    @staticmethod
    def _keep_open(c: dict[str, Any], when: Any) -> None:
        if when:
            c["open_since"] = min(int(when), c.get("open_since") or int(when))

    def _statements(self, c: dict[str, Any]) -> Page:
        page = c.get("page")
        data = self._get(STATEMENTS, {
            "sort_field": "statement_time", "sort_order": "ASC", "page_token": page or "",
            "statement_time_ge": str(c["since"]), "statement_time_lt": str(c["until"])})
        queue = []
        for s in data.get("statements") or []:
            queue.append([str(s["id"]), int(s["statement_time"]), str(s.get("payment_id") or "")])
            if s.get("payment_status") != FINAL_STATUS:
                self._keep_open(c, s["statement_time"])
        more = self._next(data, page)
        if queue:
            c.update(stage="transactions", queue=queue, page=None, statements_page=more)
        elif more:
            c.update(stage="statements", page=more)
        else:
            c.update(stage="payments", page=None)
        return Page([], c, True)

    def _transactions(self, c: dict[str, Any]) -> Page:
        (statement, when, payment), page = c["queue"][0], c.get("page")
        data = self._get(TRANSACTIONS.format(id=statement), {
            "sort_field": "order_create_time", "sort_order": "ASC", "page_token": page or ""})
        transactions = data.get("transactions") or []
        if transactions and data["currency"] != CURRENCY:
            raise ConnectorError("this TikTok shop isn't settled in Philippine pesos")
        items = [{**t, "_statement": statement, "_time": when, "_payment": payment}
                 for t in transactions]
        more = self._next(data, page)
        if more:
            c["page"] = more
        elif len(c["queue"]) > 1:
            c.update(queue=c["queue"][1:], page=None)
        elif c.get("statements_page"):
            c.update(stage="statements", page=c["statements_page"], queue=[], statements_page=None)
        else:
            c.update(stage="payments", page=None, queue=[])
        return Page(items, c, True)

    def _payments(self, c: dict[str, Any]) -> Page:
        page = c.get("page")
        data = self._get(PAYMENTS, {
            "sort_field": "create_time", "sort_order": "ASC", "page_token": page or "",
            "create_time_ge": str(c["since"]), "create_time_lt": str(c["until"])})
        items = []
        for p in data.get("payments") or []:
            if p.get("status") == FINAL_STATUS:
                # Only what the ledger needs; the (masked) bank account isn't kept.
                items.append({"_payout": True, "id": p["id"], "amount": p["amount"],
                              "time": p.get("paid_time") or p["create_time"]})
            else:
                self._keep_open(c, p.get("create_time"))
        more = self._next(data, page)
        if more:
            c["page"] = more
            return Page(items, c, True)
        since = c["until"] - OVERLAP_DAYS * DAY
        if c.get("open_since"):
            since = min(since, max(c["open_since"], c["until"] - UNPAID_DAYS * DAY))
        return Page(items, {"shop_id": c["shop_id"], "since": since}, False)

    def normalize(self, items: list[dict[str, Any]]) -> Batch:
        try:
            return self._normalize(items)
        except ConnectorError as exc:
            self.failure = exc
            raise
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
            self.failure = ConnectorError(
                f"TikTok Shop's answer wasn't in the expected form ({type(exc).__name__})")
            raise self.failure from None

    def _normalize(self, items: list[dict[str, Any]]) -> Batch:
        batch = Batch()
        for t in items:
            if t.get("_payout"):
                if t["amount"]["currency"] != CURRENCY:
                    raise ConnectorError("TikTok Shop paid this shop in another currency")
                amount, paid = centavos(t["amount"]["value"]), _at(t["time"])
                if amount > 0 and paid:
                    pid = str(t["id"])
                    batch.payouts.append(NPayout(pid, manila_date(paid), amount, "bank", pid))
                continue
            kind, day = str(t["type"]), settled_day(t["_time"])
            if kind == "ORDER":
                order_id = ref = str(t["order_id"])
                parts, net = order_parts(t)
                placed = _at(t.get("order_create_time")) or datetime(
                    day.year, day.month, day.day, 4, tzinfo=UTC)
                gross = sum(p.amount_centavos for p in parts if p.type == "sale")
                # The finance API doesn't say how the buyer paid; same default as a report import.
                batch.orders.append(NOrder(ref, placed, "completed", "ewallet", gross))
            elif kind == "RESERVE":
                ref, order_id = str(t["reserve_id"]), str(t.get("associated_order_id") or "")
                net = centavos(t["reserve_amount"])
                parts = [_adjustment(f"reserve_{t.get('reserve_status') or ''}", net)]
            else:
                ref = str(t["adjustment_id"])
                order_id = str(t.get("adjustment_order_id") or "")
                net = centavos(t["adjustment_amount"])
                parts = [_adjustment(kind, net)]
            batch.settlements.append(NSettlement(
                transaction_id=str(t["id"]), ref=ref, order_external_id=order_id or None,
                settled_on=day, net_centavos=net, statement_id=t["_statement"],
                payout_external_id=t["_payment"] or None,
                parts=[p for p in parts if p.amount_centavos]))
        return batch
