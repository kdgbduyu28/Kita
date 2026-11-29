"""Known problems planted in the demo data, so reconciliation and evals have ground truth."""

import random
from datetime import timedelta
from uuid import UUID

from kita.demo.types import GAnomaly, GBankTxn, GEvent, GroundTruth, IdGen

SHORT_PAYOUT_CENTAVOS = 120_400


def _channel_id(truth: GroundTruth, kind: str) -> UUID:
    return next(c.id for c in truth.channels if c.kind == kind)


def inject_payout_anomalies(rng: random.Random, ids: IdGen, truth: GroundTruth) -> None:
    """Anomalies that change payouts. Run before deposits are generated."""
    payouts = {p.id: p for p in truth.payouts}
    shopee, lazada, tiktok = (_channel_id(truth, k) for k in ("shopee", "lazada", "tiktok"))

    # 1. A Lazada payout paid ₱1,204.00 less than its events add up to.
    laz = [p for p in truth.payouts if p.channel_id == lazada and p.amount_centavos > 500_000]
    short = laz[len(laz) // 2]
    short.amount_centavos -= SHORT_PAYOUT_CENTAVOS
    truth.anomalies.append(GAnomaly("short_payout", {"payout_id": str(short.id)}))

    events_by_order: dict[UUID, list[GEvent]] = {}
    for e in truth.events:
        if e.order_id:
            events_by_order.setdefault(e.order_id, []).append(e)

    def paid(order_id: UUID) -> bool:
        evs = events_by_order.get(order_id, [])
        return bool(evs) and all(e.payout_id for e in evs)

    mid = truth.start + (truth.end - truth.start) / 2

    # 2. Shopee charged the shipping fee twice on one order (and paid out accordingly).
    order = next(
        o for o in truth.orders
        if o.channel_id == shopee and o.status == "completed" and o.placed_on >= mid
        and paid(o.id)
    )
    fee = next(e for e in events_by_order[order.id] if e.type == "shipping_fee_charged")
    dup = GEvent(
        ids("event"), fee.channel_id, fee.order_id, fee.payout_id, fee.type,
        fee.amount_centavos, fee.occurred_on, f"{fee.external_key}:dup",
    )
    truth.events.append(dup)
    assert fee.payout_id is not None
    payouts[fee.payout_id].amount_centavos += dup.amount_centavos
    truth.anomalies.append(
        GAnomaly("double_shipping_fee", {"order_id": str(order.id), "event_id": str(dup.id)})
    )

    # 3. A TikTok COD order delivered a month ago whose remittance never arrived.
    cutoff = truth.end - timedelta(days=30)
    cod = next(
        o for o in reversed(truth.orders)
        if o.channel_id == tiktok and o.payment_method == "cod" and o.status == "completed"
        and o.completed_on and o.completed_on <= cutoff and paid(o.id)
    )
    for e in events_by_order[cod.id]:
        assert e.payout_id is not None
        payouts[e.payout_id].amount_centavos -= e.amount_centavos
        e.payout_id = None
    truth.anomalies.append(GAnomaly("stuck_cod", {"order_id": str(cod.id)}))

    # 4. A returned Shopee order whose refund event is missing.
    ret = next(
        o for o in truth.orders
        if o.channel_id == shopee and o.status == "returned"
        and any(e.type == "refund" for e in events_by_order.get(o.id, []))
    )
    refund = next(e for e in events_by_order[ret.id] if e.type == "refund")
    if refund.payout_id:
        payouts[refund.payout_id].amount_centavos -= refund.amount_centavos
    truth.events.remove(refund)
    truth.anomalies.append(GAnomaly("return_without_refund", {"order_id": str(ret.id)}))


def inject_combined_deposit(ids: IdGen, truth: GroundTruth) -> None:
    """Two consecutive Shopee payouts arrive in the bank as one deposit."""
    shopee = _channel_id(truth, "shopee")
    sp = [p for p in truth.payouts if p.channel_id == shopee]
    a, b = sp[len(sp) // 3], sp[len(sp) // 3 + 1]
    keys = {f"dep:{a.external_id}", f"dep:{b.external_id}"}
    old = [t for t in truth.bank_txns if t.external_key in keys]
    for t in old:
        truth.bank_txns.remove(t)
    combined = GBankTxn(
        ids("bank"), "bank", max(t.posted_on for t in old), a.amount_centavos + b.amount_centavos,
        f"SHOPEE PH PAYOUT {a.reference}/{b.reference}", None,
        f"dep:{a.external_id}+{b.external_id}",
    )
    truth.bank_txns.append(combined)
    truth.anomalies.append(
        GAnomaly(
            "combined_deposit",
            {"payout_ids": f"{a.id},{b.id}", "bank_txn_id": str(combined.id)},
        )
    )
