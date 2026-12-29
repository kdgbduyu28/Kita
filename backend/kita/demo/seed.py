"""Write the generator's ground truth into the database as the demo seller."""

import secrets
from collections.abc import Iterable, Sequence
from typing import Any
from uuid import UUID

from sqlalchemy import delete, insert, select, text
from sqlalchemy.orm import Session

from kita.auth.passwords import hash_password
from kita.config import Settings
from kita.db import enter_seller_scope
from kita.demo.types import GroundTruth
from kita.models import (
    BankTransaction,
    Base,
    Channel,
    Listing,
    MoneyEvent,
    Order,
    OrderLine,
    Payout,
    Product,
    Seller,
    User,
)

CHUNK = 5_000


def _bulk(db: Session, model: type[Base], rows: Iterable[dict[str, Any]]) -> int:
    batch: list[dict[str, Any]] = []
    n = 0
    for row in rows:
        batch.append(row)
        if len(batch) == CHUNK:
            db.execute(insert(model), batch)
            n += len(batch)
            batch = []
    if batch:
        db.execute(insert(model), batch)
        n += len(batch)
    return n


def seed_demo(db: Session, truth: GroundTruth, settings: Settings) -> dict[str, int]:
    """Insert the demo seller and all its data inside the caller's transaction.

    The seller and user are written as the owner; everything else inside the seller's RLS scope.
    """
    seller = Seller(slug=truth.slug, name=truth.seller_name, tin_registered=True)
    db.add(seller)
    db.flush()
    sid: UUID = seller.id
    # The demo user has a random password nobody knows; it signs in only via /auth/demo.
    db.add(
        User(
            seller_id=sid,
            email=settings.demo_user_email,
            password_hash=hash_password(secrets.token_urlsafe(24)),
            is_demo=True,
        )
    )
    db.flush()
    enter_seller_scope(db, sid)

    counts: dict[str, int] = {}
    counts["channels"] = _bulk(
        db, Channel,
        ({"id": c.id, "seller_id": sid, "kind": c.kind, "display_name": c.display_name}
         for c in truth.channels),
    )
    counts["products"] = _bulk(
        db, Product,
        ({"id": p.id, "seller_id": sid, "name": p.name, "sku_base": p.sku_base}
         for p in truth.products),
    )
    counts["listings"] = _bulk(
        db, Listing,
        ({"id": li.id, "seller_id": sid, "channel_id": li.channel_id, "external_id": li.external_id,
          "title": li.title, "sku": li.sku, "price_centavos": li.price_centavos}
         for li in truth.listings),
    )
    counts["orders"] = _bulk(
        db, Order,
        ({"id": o.id, "seller_id": sid, "channel_id": o.channel_id, "external_id": o.external_id,
          "placed_at": o.placed_at, "placed_on": o.placed_on, "delivered_on": o.delivered_on,
          "completed_on": o.completed_on, "status": o.status, "payment_method": o.payment_method,
          "gross_centavos": o.gross_centavos,
          "platform_voucher_centavos": o.platform_voucher_centavos}
         for o in truth.orders),
    )
    counts["order_lines"] = _bulk(
        db, OrderLine,
        ({"id": ln.id, "seller_id": sid, "order_id": ln.order_id, "listing_id": ln.listing_id,
          "qty": ln.qty, "unit_price_centavos": ln.unit_price_centavos}
         for ln in truth.lines),
    )
    counts["payouts"] = _bulk(
        db, Payout,
        ({"id": p.id, "seller_id": sid, "channel_id": p.channel_id, "external_id": p.external_id,
          "paid_on": p.paid_on, "amount_centavos": p.amount_centavos,
          "destination": p.destination, "reference": p.reference}
         for p in truth.payouts),
    )
    counts["money_events"] = _bulk(
        db, MoneyEvent,
        ({"id": e.id, "seller_id": sid, "channel_id": e.channel_id, "order_id": e.order_id,
          "payout_id": e.payout_id, "type": e.type, "amount_centavos": e.amount_centavos,
          "occurred_on": e.occurred_on, "external_key": e.external_key, "meta": {}}
         for e in truth.events),
    )
    counts["bank_transactions"] = _bulk(
        db, BankTransaction,
        ({"id": t.id, "seller_id": sid, "account": t.account, "posted_on": t.posted_on,
          "amount_centavos": t.amount_centavos, "description": t.description,
          "reference": t.reference, "external_key": t.external_key}
         for t in truth.bank_txns),
    )
    counts["tax_certificates"] = _seed_certificates(db, sid, truth)
    return counts


def refresh_statistics(db: Session) -> None:
    """Tell Postgres about the rows just loaded, without waiting for autovacuum.

    Until then it plans as if the tables were empty and joins them row by row, which made the
    checks that follow many times slower. Only a table's owner may do this, so the seller's role
    is put aside for a moment; `kita.seller_id` stays set.
    """
    db.execute(text("RESET ROLE"))
    db.execute(text(
        "ANALYZE kita.channels, kita.products, kita.listings, kita.orders, kita.order_lines, "
        "kita.payouts, kita.money_events, kita.bank_transactions"))
    db.execute(text("SET LOCAL ROLE kita_app"))


def _seed_certificates(db: Session, sid: UUID, truth: GroundTruth) -> int:
    import hashlib

    from kita.demo.certificates import demo_certificates, render_certificate
    from kita.models import TaxCertificate

    channel_by_kind = {c.kind: c.id for c in truth.channels}
    rows = []
    for f in demo_certificates(truth):
        pdf = render_certificate(f)
        rows.append({
            "seller_id": sid, "channel_id": channel_by_kind[f.kind], "period": f.period,
            "payor_name": f.payor_name, "payor_tin": f.payor_tin, "payee_tin": f.payee_tin,
            "income_payment_centavos": f.income_payment_centavos,
            "tax_withheld_centavos": f.tax_withheld_centavos, "atc": f.atc,
            "filename": f"2307-{f.kind}-{f.period}.pdf", "sha256": hashlib.sha256(pdf).hexdigest(),
            "content": pdf, "extraction": {}, "method": "sample", "status": "confirmed",
        })
    return _bulk(db, TaxCertificate, rows)


def delete_demo(db: Session, slugs: Sequence[str]) -> None:
    """Delete the demo seller; foreign keys cascade to every row it owns and its sessions."""
    ids = db.scalars(select(Seller.id).where(Seller.slug.in_(slugs))).all()
    if ids:
        db.execute(delete(Seller).where(Seller.id.in_(ids)))
