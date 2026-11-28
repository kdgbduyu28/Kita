"""How each sales channel behaves in the demo. Illustrative values, not platform data."""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class ChannelProfile:
    kind: str
    display_name: str
    share_of_orders: float
    cod_share: float
    return_rate: float
    failed_delivery_rate: float  # of COD orders
    delivery_days: tuple[int, int]
    buyer_confirm_days: int
    payout_weekday: int | None  # 0 = Monday; None = daily
    payout_lag_days: int  # events must be at least this old to be paid out
    destination: str
    shipping_charge_centavos: int
    shipping_subsidy_share: str  # Decimal string; part of the shipping fee the platform covers
    is_marketplace: bool


PROFILES: tuple[ChannelProfile, ...] = (
    ChannelProfile(
        "shopee", "Shopee", 0.45, 0.35, 0.04, 0.08, (2, 6), 3, 0, 1, "bank", 9500, "0.3", True
    ),
    ChannelProfile(
        "lazada", "Lazada", 0.25, 0.30, 0.05, 0.08, (3, 7), 3, 2, 1, "bank", 10000, "0.2", True
    ),
    ChannelProfile(
        "tiktok", "TikTok Shop", 0.20, 0.40, 0.06, 0.08, (2, 6), 3, 4, 1, "gcash", 9000, "0.4", True
    ),
    ChannelProfile(
        "shopify", "Lakbay Bags website", 0.10, 0.0, 0.03, 0.0, (2, 5), 0, None, 2, "bank", 0, "0",
        False,
    ),
)

PROFILE_BY_KIND = {p.kind: p for p in PROFILES}
