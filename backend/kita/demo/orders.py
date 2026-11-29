"""A year of orders with PH sale-day spikes, COD, failed deliveries and returns."""

import math
import random
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from kita.demo.profiles import ChannelProfile
from kita.demo.types import GChannel, GLine, GListing, GOrder, IdGen
from kita.timeutil import MANILA, manila_date

BASE_ORDERS_PER_DAY = 25
CANCEL_RATE = 0.02
RETURN_AFTER_DAYS = 5


def day_multiplier(day: date) -> float:
    """Double-day sales (9.9, 10.10, 11.11, 12.12) and paydays (15th, 30th)."""
    if day.month == day.day and day.month in (9, 10, 11, 12):
        return 4.0
    if day.day in (15, 30):
        return 1.5
    return 1.0


def placed_at_for(day: date, hour: int, minute: int) -> datetime:
    """A Manila wall-clock time on `day`, as an aware UTC timestamp."""
    return datetime.combine(day, time(hour, minute), tzinfo=MANILA).astimezone(UTC)


def _count(rng: random.Random, lam: float) -> int:
    return max(0, round(rng.gauss(lam, math.sqrt(lam))))


def generate_orders(
    rng: random.Random,
    ids: IdGen,
    channels: list[GChannel],
    listings: list[GListing],
    profiles: dict[str, ChannelProfile],
    start: date,
    end: date,
) -> tuple[list[GOrder], list[GLine]]:
    by_channel: defaultdict[UUID, list[GListing]] = defaultdict(list)
    for listing in listings:
        by_channel[listing.channel_id].append(listing)
    weights = [profiles[c.kind].share_of_orders for c in channels]

    orders: list[GOrder] = []
    lines: list[GLine] = []
    seq: defaultdict[str, int] = defaultdict(int)
    day = start
    while day <= end:
        for _ in range(_count(rng, BASE_ORDERS_PER_DAY * day_multiplier(day))):
            ch = rng.choices(channels, weights)[0]
            prof = profiles[ch.kind]
            seq[ch.kind] += 1
            order_id = ids("order")
            placed_at = placed_at_for(day, rng.randint(8, 23), rng.randint(0, 59))
            placed_on = manila_date(placed_at)

            gross = 0
            pool = by_channel[ch.id]
            for listing in rng.sample(pool, min(len(pool), rng.choice([1, 1, 1, 2, 3]))):
                qty = rng.choice([1, 1, 1, 2])
                lines.append(GLine(ids("line"), order_id, listing.id, qty, listing.price_centavos))
                gross += qty * listing.price_centavos

            if ch.kind == "shopify":
                method = "card" if rng.random() < 0.6 else "ewallet"
            else:
                method = "cod" if rng.random() < prof.cod_share else "ewallet"
            voucher = min(rng.randint(20, 100) * 100, gross // 2)
            seller_voucher = voucher if rng.random() < 0.2 else 0
            platform_voucher = (
                rng.randint(10, 150) * 100 if prof.is_marketplace and rng.random() < 0.25 else 0
            )

            delivered_on = completed_on = returned_on = None
            transit = placed_on + timedelta(days=rng.randint(*prof.delivery_days))
            if rng.random() < CANCEL_RATE:
                status = "cancelled"
            elif method == "cod" and rng.random() < prof.failed_delivery_rate:
                status = "failed_delivery" if transit <= end else "in_transit"
                returned_on = transit if transit <= end else None
            elif transit > end:
                status = "in_transit"
            else:
                delivered_on = transit
                completed_on = transit + timedelta(days=prof.buyer_confirm_days)
                if completed_on > end:
                    status, completed_on = "delivered", None
                elif rng.random() < prof.return_rate and (
                    completed_on + timedelta(days=RETURN_AFTER_DAYS) <= end
                ):
                    status = "returned"
                    returned_on = completed_on + timedelta(days=RETURN_AFTER_DAYS)
                else:
                    status = "completed"

            orders.append(
                GOrder(
                    id=order_id,
                    channel_id=ch.id,
                    external_id=f"{ch.kind[:2].upper()}-{placed_on:%y%m%d}-{seq[ch.kind]:06d}",
                    placed_at=placed_at,
                    placed_on=placed_on,
                    delivered_on=delivered_on,
                    completed_on=completed_on,
                    returned_on=returned_on,
                    status=status,
                    payment_method=method,
                    gross_centavos=gross,
                    platform_voucher_centavos=platform_voucher,
                    seller_voucher_centavos=seller_voucher,
                )
            )
        day += timedelta(days=1)
    return orders, lines
