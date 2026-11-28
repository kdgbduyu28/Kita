"""Plain records produced by the demo generator: the ground truth for the demo and the evals."""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from uuid import NAMESPACE_URL, UUID, uuid5

_NS = uuid5(NAMESPACE_URL, "https://kita.local/demo")


class IdGen:
    """Reproducible UUIDs: the same seed always yields the same ids in the same order."""

    def __init__(self, seed: int) -> None:
        self.seed = seed
        self._counts: defaultdict[str, int] = defaultdict(int)

    def __call__(self, kind: str) -> UUID:
        self._counts[kind] += 1
        return uuid5(_NS, f"{self.seed}:{kind}:{self._counts[kind]}")


@dataclass(frozen=True, slots=True)
class GChannel:
    id: UUID
    kind: str
    display_name: str


@dataclass(frozen=True, slots=True)
class GProduct:
    id: UUID
    name: str
    sku_base: str


@dataclass(frozen=True, slots=True)
class GListing:
    id: UUID
    channel_id: UUID
    product_id: UUID  # ground truth for the product-matching eval (Plan 7)
    external_id: str
    title: str
    sku: str
    price_centavos: int


@dataclass(frozen=True, slots=True)
class GOrder:
    id: UUID
    channel_id: UUID
    external_id: str
    placed_at: datetime
    placed_on: date
    delivered_on: date | None
    completed_on: date | None
    returned_on: date | None  # return or failed-delivery date; generator-only
    status: str
    payment_method: str
    gross_centavos: int
    platform_voucher_centavos: int
    seller_voucher_centavos: int


@dataclass(frozen=True, slots=True)
class GLine:
    id: UUID
    order_id: UUID
    listing_id: UUID
    qty: int
    unit_price_centavos: int


@dataclass(slots=True)
class GEvent:
    id: UUID
    channel_id: UUID
    order_id: UUID | None
    payout_id: UUID | None
    type: str
    amount_centavos: int
    occurred_on: date
    external_key: str


@dataclass(slots=True)
class GPayout:
    id: UUID
    channel_id: UUID
    external_id: str
    paid_on: date
    amount_centavos: int
    destination: str
    reference: str


@dataclass(slots=True)
class GBankTxn:
    id: UUID
    account: str
    posted_on: date
    amount_centavos: int
    description: str
    reference: str | None
    external_key: str


@dataclass(frozen=True, slots=True)
class GAnomaly:
    kind: str
    refs: dict[str, str]


@dataclass(slots=True)
class GroundTruth:
    seed: int
    start: date
    end: date
    seller_name: str
    slug: str
    channels: list[GChannel] = field(default_factory=list)
    products: list[GProduct] = field(default_factory=list)
    listings: list[GListing] = field(default_factory=list)
    orders: list[GOrder] = field(default_factory=list)
    lines: list[GLine] = field(default_factory=list)
    events: list[GEvent] = field(default_factory=list)
    payouts: list[GPayout] = field(default_factory=list)
    bank_txns: list[GBankTxn] = field(default_factory=list)
    anomalies: list[GAnomaly] = field(default_factory=list)
