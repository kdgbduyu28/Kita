"""Fee and tax rules as data, shared by the migration that loads them and the demo generator.

Fee rates are illustrative demo values, not the platforms' current schedules.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

RR16_SOURCE = (
    "https://insightplus.bakermckenzie.com/bm/tax/philippines-bureau-of-internal-revenue-"
    "issues-regulations-on-withholding-tax-on-remittances-by-online-platforms-to-online-"
    "sellersmerchants"
)
_START = date(2024, 1, 1)
# RR 16-2023 took effect 2024-01-11 (RMC 8-2024 then gave platforms 90 days from 2024-01-15
# before withholding applied in practice). Sellers with annual gross remittances of ₱500,000 or
# less who file a sworn declaration are exempt (Seller.withholding_exempt).
RR16_START = date(2024, 1, 11)


@dataclass(frozen=True)
class RuleSpec:
    key: str
    value: Decimal
    effective_from: date
    effective_to: date | None
    source_url: str | None
    note: str
    illustrative: bool


def _fee(key: str, value: str, note: str) -> RuleSpec:
    return RuleSpec(key, Decimal(value), _START, None, None, note, True)


RULES: tuple[RuleSpec, ...] = (
    _fee("fee.commission.shopee", "0.08", "Demo commission rate for Shopee"),
    _fee("fee.transaction.shopee", "0.0224", "Demo transaction fee for Shopee"),
    _fee("fee.commission.lazada", "0.07", "Demo commission rate for Lazada"),
    _fee("fee.transaction.lazada", "0.0224", "Demo payment fee for Lazada"),
    _fee("fee.commission.tiktok", "0.06", "Demo commission rate for TikTok Shop"),
    _fee("fee.transaction.tiktok", "0.03", "Demo transaction fee for TikTok Shop"),
    _fee("fee.processing_pct.paymongo.card", "0.035", "Demo PayMongo card rate"),
    _fee("fee.processing_fixed_centavos.paymongo.card", "1500", "Demo PayMongo fixed card fee"),
    _fee("fee.processing_pct.paymongo.ewallet", "0.025", "Demo PayMongo e-wallet rate"),
    RuleSpec(
        "withholding.rr16_2023.rate",
        Decimal("0.01"),
        RR16_START,
        None,
        RR16_SOURCE,
        "RR 16-2023: 1% withholding on remittances by online platforms to sellers",
        False,
    ),
    RuleSpec(
        "withholding.rr16_2023.base_share",
        Decimal("0.5"),
        RR16_START,
        None,
        RR16_SOURCE,
        "RR 16-2023: the tax base is one-half of the gross remittance",
        False,
    ),
    # Illustrative borrowing-capacity constants (loaded by migration 0008).
    _fee("capacity.advance_rate", "0.30", "Share of verified monthly cash a lender might advance"),
    _fee("capacity.term_months", "6", "Illustrative loan term in months"),
    _fee("capacity.stability_floor", "0.5", "Lowest stability haircut"),
    _fee("capacity.history_months", "6", "Months of verified deposits used"),
)


def rule_value(key: str, on: date) -> Decimal:
    """The value of a rule on a given date. Raises KeyError if none applies."""
    for spec in RULES:
        if (
            spec.key == key
            and spec.effective_from <= on
            and (spec.effective_to is None or on < spec.effective_to)
        ):
            return spec.value
    raise KeyError(key)
