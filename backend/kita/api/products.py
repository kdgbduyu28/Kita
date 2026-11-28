from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from kita.ai.matcher import make_judge
from kita.ai.router import routes_for
from kita.auth.deps import CurrentUser, SellerDB
from kita.domain.matching import run_matching
from kita.models import (
    Channel,
    EvalCandidate,
    Listing,
    ListingProductMatch,
    Order,
    OrderLine,
    Product,
)

router = APIRouter(tags=["products"])


class MatchOut(BaseModel):
    id: UUID
    listing_id: UUID
    listing_title: str
    listing_sku: str
    channel: str
    product_id: UUID | None
    product_name: str | None
    confidence: float
    method: str
    route: str | None
    status: str
    reason: str | None
    candidates: list[dict[str, Any]]


class DecideIn(BaseModel):
    product_id: UUID | None


class ProductOut(BaseModel):
    id: UUID
    name: str
    sku_base: str
    listings: int
    units_by_channel: dict[str, int]
    sales_by_channel: dict[str, int]


@router.post("/matching/run")
def run(db: SellerDB, user: CurrentUser,
        x_claude_key: Annotated[str | None, Header()] = None) -> dict[str, int]:
    routes = routes_for("product_match", source="sample" if user.is_demo else "upload",
                        claude_key=x_claude_key)
    s = run_matching(db, user.seller_id, judge=make_judge(routes) if routes else None)
    return s.__dict__


@router.get("/matching")
def list_matches(db: SellerDB, status: str = "proposed") -> list[MatchOut]:
    rows = db.execute(
        select(ListingProductMatch, Listing, Channel.display_name, Product.name)
        .join(Listing, Listing.id == ListingProductMatch.listing_id)
        .join(Channel, Channel.id == Listing.channel_id)
        .outerjoin(Product, Product.id == ListingProductMatch.product_id)
        .where(ListingProductMatch.status == status)
        .order_by(ListingProductMatch.confidence.desc())
        .limit(200)
    ).all()
    return [MatchOut(id=m.id, listing_id=li.id, listing_title=li.title, listing_sku=li.sku,
                     channel=ch, product_id=m.product_id, product_name=pn,
                     confidence=m.confidence, method=m.method, route=m.route, status=m.status,
                     reason=m.reason, candidates=m.candidates) for m, li, ch, pn in rows]


@router.post("/matching/{match_id}/decide")
def decide(db: SellerDB, match_id: UUID, body: DecideIn) -> dict[str, str]:
    m = db.get(ListingProductMatch, match_id)
    if m is None:
        raise HTTPException(404, "match not found")
    if body.product_id is not None and db.get(Product, body.product_id) is None:
        raise HTTPException(422, "unknown product")
    if body.product_id != m.product_id:
        db.add(EvalCandidate(seller_id=m.seller_id, source="matching", ref_id=m.id, payload={
            "listing_id": str(m.listing_id), "proposed": str(m.product_id),
            "decided": str(body.product_id), "method": m.method, "candidates": m.candidates}))
    m.product_id = body.product_id
    m.status = "confirmed" if body.product_id else "rejected"
    m.method, m.confidence, m.reason = "human", 1.0, "decided by the seller"
    db.flush()
    return {"status": m.status}


@router.get("/products")
def products(db: SellerDB) -> list[ProductOut]:
    # A listing counts toward a product through a confirmed match, or (for the website store)
    # its catalog SKU.
    matched = (
        select(ListingProductMatch.listing_id.label("listing_id"),
               ListingProductMatch.product_id.label("product_id"))
        .where(ListingProductMatch.status == "confirmed")
        .union_all(
            select(Listing.id, Product.id)
            .join(Product, Product.sku_base == Listing.sku)
            .join(Channel, Channel.id == Listing.channel_id)
            .where(Channel.kind == "shopify")
        )
        .subquery()
    )
    units = db.execute(
        select(matched.c.product_id, Channel.display_name, func.sum(OrderLine.qty),
               func.sum(OrderLine.qty * OrderLine.unit_price_centavos))
        .join(OrderLine, OrderLine.listing_id == matched.c.listing_id)
        .join(Order, Order.id == OrderLine.order_id)
        .join(Channel, Channel.id == Order.channel_id)
        .where(Order.status.in_(("completed", "delivered")))
        .group_by(matched.c.product_id, Channel.display_name)
    ).all()
    counts = dict(db.execute(select(matched.c.product_id, func.count()).group_by(
        matched.c.product_id)).all())
    by: dict[UUID, tuple[dict[str, int], dict[str, int]]] = {}
    for pid, channel, qty, sales in units:
        u, s = by.setdefault(pid, ({}, {}))
        u[channel] = int(qty)
        s[channel] = int(sales)
    out = [ProductOut(id=p.id, name=p.name, sku_base=p.sku_base, listings=counts.get(p.id, 0),
                      units_by_channel=by.get(p.id, ({}, {}))[0],
                      sales_by_channel=by.get(p.id, ({}, {}))[1])
           for p in db.scalars(select(Product)).all()]
    return sorted(out, key=lambda p: -sum(p.sales_by_channel.values()))
