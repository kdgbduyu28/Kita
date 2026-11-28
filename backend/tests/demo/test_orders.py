import statistics
from collections import Counter
from datetime import UTC, date, datetime

from kita.demo.orders import placed_at_for
from kita.timeutil import manila_date
from tests.demo.conftest import small_world


def test_same_seed_same_orders_different_seed_different() -> None:
    a = small_world(1)[2]
    b = small_world(1)[2]
    c = small_world(2)[2]
    assert [(o.external_id, o.gross_centavos) for o in a] == [(o.external_id, o.gross_centavos) for o in b]
    assert [o.gross_centavos for o in a] != [o.gross_centavos for o in c]


def test_double_day_spike() -> None:
    orders = small_world(3)[2]
    per_day = Counter(o.placed_on for o in orders)
    median = statistics.median(per_day.values())
    assert per_day[date(2026, 10, 10)] >= 3 * median


def test_placed_on_is_manila_date() -> None:
    orders = small_world(4)[2]
    assert all(o.placed_on == manila_date(o.placed_at) for o in orders)
    late = placed_at_for(date(2026, 11, 30), 23, 30)
    assert late == datetime(2026, 11, 30, 15, 30, tzinfo=UTC)
    assert manila_date(late) == date(2026, 11, 30)


def test_lines_match_order_channel_and_methods_are_valid() -> None:
    channels, listings, orders, lines, *_ = small_world(5)
    kind = {c.id: c.kind for c in channels}
    listing_channel = {li.id: li.channel_id for li in listings}
    order_channel = {o.id: o.channel_id for o in orders}
    assert all(listing_channel[ln.listing_id] == order_channel[ln.order_id] for ln in lines)
    assert not any(o.payment_method == "cod" for o in orders if kind[o.channel_id] == "shopify")
    assert all(o.payment_method == "cod" for o in orders if o.status == "failed_delivery")
    assert all(o.gross_centavos > 0 for o in orders)
