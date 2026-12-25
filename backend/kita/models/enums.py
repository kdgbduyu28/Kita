from enum import StrEnum


# Channel.status when only the seller can revive a live connection; scheduled syncs skip it.
RECONNECT = "reconnect"


class ChannelKind(StrEnum):
    shopee = "shopee"
    lazada = "lazada"
    tiktok = "tiktok"
    shopify = "shopify"
    paymongo = "paymongo"
    xendit = "xendit"
    gcash = "gcash"
    bank = "bank"
    xero = "xero"


class OrderStatus(StrEnum):
    in_transit = "in_transit"
    delivered = "delivered"
    completed = "completed"
    returned = "returned"
    failed_delivery = "failed_delivery"
    cancelled = "cancelled"


class PaymentMethod(StrEnum):
    cod = "cod"
    ewallet = "ewallet"
    card = "card"


class EventType(StrEnum):
    sale = "sale"
    seller_voucher = "seller_voucher"
    commission = "commission"
    transaction_fee = "transaction_fee"
    service_fee = "service_fee"
    shipping_fee_charged = "shipping_fee_charged"
    shipping_subsidy = "shipping_subsidy"
    return_shipping = "return_shipping"
    refund = "refund"
    withholding_tax = "withholding_tax"
    adjustment = "adjustment"


class PayoutDestination(StrEnum):
    bank = "bank"
    gcash = "gcash"


def check_in(column: str, enum: type[StrEnum]) -> str:
    """SQL CHECK expression limiting a text column to an enum's values."""
    values = ", ".join(f"'{m.value}'" for m in enum)
    return f"{column} IN ({values})"
