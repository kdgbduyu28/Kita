"""Small hand-built sellers for API tests."""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from uuid import UUID

from kita.auth.passwords import hash_password
from kita.db import seller_session, system_session
from kita.models import Channel, Listing, MoneyEvent, Order, OrderLine, Payout, User


@dataclass
class Shop:
    seller_id: UUID
    email: str
    channel_id: UUID = field(default=UUID(int=0))
    order_ids: list[UUID] = field(default_factory=list)


def add_user(seller_id: UUID, email: str, pw: str = "pass-1234") -> None:
    with system_session() as db:
        db.add(User(seller_id=seller_id, email=email, password_hash=hash_password(pw)))


def build_shop(seller_id: UUID, email: str) -> Shop:
    """3 Shopee orders in Nov 2026 and 1 payout covering the first two."""
    add_user(seller_id, email)
    shop = Shop(seller_id, email)
    with seller_session(seller_id) as db:
        ch = Channel(seller_id=seller_id, kind="shopee", display_name="Shopee")
        db.add(ch)
        db.flush()
        shop.channel_id = ch.id
        listing = Listing(
            seller_id=seller_id, channel_id=ch.id, external_id="L1", title="Canvas Tote",
            sku="LB-TOT", price_centavos=50_000,
        )
        db.add(listing)
        payout = Payout(
            seller_id=seller_id, channel_id=ch.id, external_id="PO1", paid_on=date(2026, 11, 20),
            amount_centavos=0, destination="bank", reference="SHO1",
        )
        db.add(payout)
        db.flush()
        # (placed_on, events) per order; the last order sits on Nov 30 Manila time.
        specs = [
            (date(2026, 11, 3), [("sale", 50_000), ("commission", -4_000), ("transaction_fee", -1_120)], True),
            (date(2026, 11, 10), [("sale", 100_000), ("seller_voucher", -5_000), ("withholding_tax", -475)], True),
            (date(2026, 11, 30), [("sale", 50_000), ("shipping_fee_charged", -9_500)], False),
        ]
        total = 0
        for n, (day, evs, paid) in enumerate(specs, 1):
            order = Order(
                seller_id=seller_id, channel_id=ch.id, external_id=f"SH-{n}",
                placed_at=datetime(day.year, day.month, day.day, 3, 0, tzinfo=UTC), placed_on=day,
                delivered_on=day, completed_on=day, status="completed", payment_method="ewallet",
                gross_centavos=evs[0][1], platform_voucher_centavos=0,
            )
            db.add(order)
            db.flush()
            shop.order_ids.append(order.id)
            db.add(OrderLine(seller_id=seller_id, order_id=order.id, listing_id=listing.id, qty=1,
                             unit_price_centavos=evs[0][1]))
            for type_, amount in evs:
                db.add(MoneyEvent(
                    seller_id=seller_id, channel_id=ch.id, order_id=order.id,
                    payout_id=payout.id if paid else None, type=type_, amount_centavos=amount,
                    occurred_on=day, external_key=f"SH-{n}:{type_}",
                ))
                if paid:
                    total += amount
        payout.amount_centavos = total
    return shop
