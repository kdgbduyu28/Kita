import random
from datetime import date

import pytest

from kita.demo.catalog import build_catalog
from kita.demo.generate import generate
from kita.demo.orders import generate_orders
from kita.demo.profiles import PROFILE_BY_KIND, PROFILES
from kita.demo.settlement import settle
from kita.demo.types import GChannel, GroundTruth, IdGen


def small_world(seed: int, start: date = date(2026, 9, 1), end: date = date(2026, 10, 31)):  # type: ignore[no-untyped-def]
    rng = random.Random(seed)
    ids = IdGen(seed)
    channels = [GChannel(ids("channel"), p.kind, p.display_name) for p in PROFILES]
    products, listings = build_catalog(rng, ids, channels)
    orders, lines = generate_orders(rng, ids, channels, listings, PROFILE_BY_KIND, start, end)
    events, payouts, deposits = settle(rng, ids, orders, channels, PROFILE_BY_KIND, start, end)
    return channels, listings, orders, lines, events, payouts, deposits


@pytest.fixture(scope="session")
def demo_truth() -> GroundTruth:
    return generate(7)
