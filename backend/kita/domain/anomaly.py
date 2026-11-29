"""Classic statistics next to the LLM: flag payouts whose deductions are unusual for their channel.

The measure is each payout's effective take rate: 1 − payout ÷ sales settled in it. A robust
z-score (median and MAD) keeps big sale days from hiding or causing flags on their own.
"""

import statistics
from collections import defaultdict
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from kita.models import Channel, MoneyEvent, Payout

Z_THRESHOLD = 3.5
MIN_HISTORY = 8


def robust_z(values: list[float]) -> list[float]:
    if not values:
        return []
    med = statistics.median(values)
    mad = statistics.median(abs(v - med) for v in values) * 1.4826
    if mad == 0:
        return [0.0 for _ in values]
    return [(v - med) / mad for v in values]


@dataclass(frozen=True)
class PayoutStat:
    payout_id: UUID
    channel_id: UUID
    channel_name: str
    amount: int
    sales: int
    take_rate: float
    z: float


def payout_take_rates(db: Session) -> list[PayoutStat]:
    sales = func.coalesce(
        func.sum(MoneyEvent.amount_centavos).filter(MoneyEvent.type == "sale"), 0
    )
    rows = db.execute(
        select(Payout.id, Payout.channel_id, Channel.display_name, Payout.amount_centavos, sales)
        .join(Channel, Channel.id == Payout.channel_id)
        .outerjoin(MoneyEvent, MoneyEvent.payout_id == Payout.id)
        .group_by(Payout.id, Payout.channel_id, Channel.display_name, Payout.amount_centavos)
        .order_by(Payout.paid_on)
    ).all()
    by_channel: defaultdict[UUID, list[tuple[UUID, str, int, int, float]]] = defaultdict(list)
    for pid, cid, name, amount, sale_sum in rows:
        sale_sum = int(sale_sum or 0)  # SUM(bigint) comes back as Decimal
        if sale_sum > 0:
            by_channel[cid].append((pid, name, amount, sale_sum, 1 - amount / sale_sum))
    stats: list[PayoutStat] = []
    for cid, items in by_channel.items():
        zs = robust_z([t[4] for t in items]) if len(items) >= MIN_HISTORY else [0.0] * len(items)
        for (pid, name, amount, sale_sum, rate), z in zip(items, zs, strict=True):
            stats.append(PayoutStat(pid, cid, name, amount, sale_sum, rate, z))
    return stats
