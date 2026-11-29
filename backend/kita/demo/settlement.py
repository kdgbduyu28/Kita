"""Turn orders into money events, payouts and bank or GCash deposits."""

import random
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from kita.demo.profiles import ChannelProfile
from kita.demo.types import GBankTxn, GChannel, GEvent, GOrder, GPayout, IdGen
from kita.money import pct
from kita.rules_data import rule_value


def withholding_amount(sale: int, seller_voucher: int, on: date) -> int:
    """RR 16-2023: rate × (base share × gross remittance). Returned as a negative event amount.

    In the demo, gross remittance = sale minus the seller-funded voucher (shipping excluded).
    """
    base = pct(sale - seller_voucher, rule_value("withholding.rr16_2023.base_share", on))
    return -pct(base, rule_value("withholding.rr16_2023.rate", on))


def _processing_fee(order: GOrder) -> int:
    on = order.completed_on or order.placed_on
    if order.payment_method == "card":
        fixed = int(rule_value("fee.processing_fixed_centavos.paymongo.card", on))
        return pct(order.gross_centavos, rule_value("fee.processing_pct.paymongo.card", on)) + fixed
    return pct(order.gross_centavos, rule_value("fee.processing_pct.paymongo.ewallet", on))


def order_events(
    ids: IdGen, order: GOrder, kind: str, prof: ChannelProfile, withholding_exempt: bool = False
) -> list[GEvent]:
    events: list[GEvent] = []

    # Keys are "{order}:{type}", the same scheme the report importer uses, so importing a
    # platform report over the demo ledger finds these events instead of duplicating them.
    def add(type_: str, amount: int, on: date, suffix: str = "") -> None:
        if amount:
            events.append(
                GEvent(
                    ids("event"), order.channel_id, order.id, None, type_, amount, on,
                    f"{order.external_id}:{type_}{suffix}",
                )
            )

    shipping = prof.shipping_charge_centavos
    if order.status in ("completed", "returned") and order.completed_on:
        on = order.completed_on
        gross, sv = order.gross_centavos, order.seller_voucher_centavos
        add("sale", gross, on)
        add("seller_voucher", -sv, on)
        if prof.is_marketplace:
            add("commission", -pct(gross, rule_value(f"fee.commission.{kind}", on)), on)
            add("transaction_fee", -pct(gross, rule_value(f"fee.transaction.{kind}", on)), on)
            add("shipping_fee_charged", -shipping, on)
            add("shipping_subsidy", pct(shipping, Decimal(prof.shipping_subsidy_share)), on)
            if not withholding_exempt:
                add("withholding_tax", withholding_amount(gross, sv, on), on)
        else:
            add("transaction_fee", -_processing_fee(order), on)
        if order.status == "returned" and order.returned_on:
            add("refund", -(gross - sv), order.returned_on)
            add("return_shipping", -shipping, order.returned_on)
    elif order.status == "failed_delivery" and order.returned_on:
        add("return_shipping", -shipping, order.returned_on)
    return events


def _payout_days(prof: ChannelProfile, start: date, end: date) -> list[date]:
    days = []
    d = start
    while d <= end:
        if prof.payout_weekday is None or d.weekday() == prof.payout_weekday:
            days.append(d)
        d += timedelta(days=1)
    return days


def build_payouts(
    ids: IdGen,
    events: list[GEvent],
    channels: list[GChannel],
    profiles: dict[str, ChannelProfile],
    start: date,
    end: date,
) -> list[GPayout]:
    """Pay out every unpaid event old enough, per channel schedule. Links events to payouts."""
    by_channel: defaultdict[UUID, list[GEvent]] = defaultdict(list)
    for e in events:
        by_channel[e.channel_id].append(e)
    payouts: list[GPayout] = []
    for ch in channels:
        prof = profiles[ch.kind]
        pending = sorted(by_channel[ch.id], key=lambda e: (e.occurred_on, e.external_key))
        unpaid: list[GEvent] = []
        i = 0
        n = 0
        for day in _payout_days(prof, start, end):
            cutoff = day - timedelta(days=prof.payout_lag_days)
            while i < len(pending) and pending[i].occurred_on <= cutoff:
                unpaid.append(pending[i])
                i += 1
            total = sum(e.amount_centavos for e in unpaid)
            if total <= 0:
                continue
            n += 1
            payout = GPayout(
                id=ids("payout"),
                channel_id=ch.id,
                external_id=f"{ch.kind.upper()}-PO-{n:05d}",
                paid_on=day,
                amount_centavos=total,
                destination=prof.destination,
                reference=f"{ch.kind[:3].upper()}{day:%Y%m%d}{n:04d}",
            )
            for e in unpaid:
                e.payout_id = payout.id
            unpaid = []
            payouts.append(payout)
    return payouts


def make_deposits(
    seed: int,
    ids: IdGen,
    payouts: list[GPayout],
    channels: list[GChannel],
    start: date,
    end: date,
) -> list[GBankTxn]:
    """One deposit per payout, plus everyday debits so matching isn't trivial."""
    rng = random.Random(seed + 1)
    kind_of = {c.id: c.kind for c in channels}
    txns: list[GBankTxn] = []
    for p in payouts:
        posted = p.paid_on + timedelta(days=1 if p.destination == "bank" else 0)
        txns.append(
            GBankTxn(
                ids("bank"), p.destination, posted, p.amount_centavos,
                f"{kind_of[p.channel_id].upper()} PH PAYOUT {p.reference}", p.reference,
                f"dep:{p.external_id}",
            )
        )
    n = 0
    d = start
    while d <= end:
        if d.day == 5:
            n += 1
            txns.append(
                GBankTxn(ids("bank"), "bank", d, -1_500_000, "RENT STOCKROOM", None, f"debit:{n}")
            )
        if d.weekday() in (1, 3):
            n += 1
            amount = -rng.randint(10, 30) * 10_000
            txns.append(
                GBankTxn(ids("bank"), "bank", d, amount, "COURIER WALLET TOP-UP", None,
                         f"debit:{n}")
            )
        d += timedelta(days=1)
    return txns


def settle(
    rng: random.Random,
    ids: IdGen,
    orders: list[GOrder],
    channels: list[GChannel],
    profiles: dict[str, ChannelProfile],
    start: date,
    end: date,
    withholding_exempt: bool = False,
) -> tuple[list[GEvent], list[GPayout], list[GBankTxn]]:
    kind_of = {c.id: c.kind for c in channels}
    events: list[GEvent] = []
    for order in orders:
        kind = kind_of[order.channel_id]
        events.extend(order_events(ids, order, kind, profiles[kind], withholding_exempt))
    payouts = build_payouts(ids, events, channels, profiles, start, end)
    deposits = make_deposits(ids.seed, ids, payouts, channels, start, end)
    return events, payouts, deposits
