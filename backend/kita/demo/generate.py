"""Lakbay Bags: twelve months of synthetic PH multi-channel selling, with known anomalies."""

import hashlib
import random
from dataclasses import astuple
from datetime import date, timedelta

from kita.demo.anomalies import inject_combined_deposit, inject_payout_anomalies
from kita.demo.catalog import build_catalog
from kita.demo.orders import generate_orders
from kita.demo.profiles import PROFILE_BY_KIND, PROFILES
from kita.demo.settlement import build_payouts, make_deposits, order_events
from kita.demo.types import GChannel, GroundTruth, IdGen

DEMO_END = date(2026, 11, 28)


def generate(seed: int = 7, end: date = DEMO_END, months: int = 12) -> GroundTruth:
    rng = random.Random(seed)
    ids = IdGen(seed)
    start = end - timedelta(days=round(months * 30.4))
    truth = GroundTruth(seed=seed, start=start, end=end, seller_name="Lakbay Bags",
                        slug="lakbay-bags")

    truth.channels = [GChannel(ids("channel"), p.kind, p.display_name) for p in PROFILES]
    truth.products, truth.listings = build_catalog(rng, ids, truth.channels)
    truth.orders, truth.lines = generate_orders(
        rng, ids, truth.channels, truth.listings, PROFILE_BY_KIND, start, end
    )
    kind_of = {c.id: c.kind for c in truth.channels}
    for order in truth.orders:
        kind = kind_of[order.channel_id]
        truth.events.extend(order_events(ids, order, kind, PROFILE_BY_KIND[kind]))
    truth.payouts = build_payouts(ids, truth.events, truth.channels, PROFILE_BY_KIND, start, end)
    inject_payout_anomalies(rng, ids, truth)
    truth.bank_txns = make_deposits(seed, ids, truth.payouts, truth.channels, start, end)
    inject_combined_deposit(ids, truth)
    return truth


def fingerprint(truth: GroundTruth) -> str:
    """A stable hash of every record, for determinism tests."""
    h = hashlib.sha256()
    for group in (
        truth.channels, truth.products, truth.listings, truth.orders, truth.lines,
        truth.events, truth.payouts, truth.bank_txns, truth.anomalies,
    ):
        for record in group:
            h.update(repr(astuple(record)).encode())
    return h.hexdigest()
