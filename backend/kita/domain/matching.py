"""Match marketplace listings to the seller's products: SKU rule, then similarity, then a judge."""

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from kita.models import Channel, Listing, ListingProductMatch, Product
from kita.rag.models import embed

AUTO_CONFIRM = 0.85
JUDGE_BELOW = 0.9
_SUFFIX = re.compile(r"-(LZ|SP|TT|TK)$", re.I)
_NOISE = re.compile(r"[^\w\s]|\b(cod|free shipping|bestseller|unisex|water-resistant)\b", re.I)


def clean_sku(sku: str) -> str:
    return _SUFFIX.sub("", sku.strip()).upper()


def clean_title(title: str) -> str:
    return re.sub(r"\s+", " ", _NOISE.sub(" ", title)).strip().lower()


@dataclass(frozen=True)
class Candidate:
    product_id: UUID
    name: str
    score: float
    price_ratio: float


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def candidates_for(
    listings: list[Listing], products: list[Product], prices: dict[UUID, int],
    use_embeddings: bool = True,
) -> dict[UUID, list[Candidate]]:
    titles = [clean_title(li.title) for li in listings]
    names = [clean_title(p.name) for p in products]
    vectors = embed(titles + names) if use_embeddings else None
    out: dict[UUID, list[Candidate]] = {}
    for i, li in enumerate(listings):
        scored = []
        for j, p in enumerate(products):
            if vectors:
                sim = _cosine(vectors[i], vectors[len(listings) + j])
            else:
                sim = fuzz.token_set_ratio(titles[i], names[j]) / 100
            ref = prices.get(p.id)
            ratio = li.price_centavos / ref if ref else 1.0
            price_factor = 1.0 if 0.8 <= ratio <= 1.25 else 0.85
            scored.append(Candidate(p.id, p.name, round(sim * price_factor, 4), round(ratio, 3)))
        out[li.id] = sorted(scored, key=lambda c: -c.score)[:3]
    return out


def reference_prices(db: Session) -> dict[UUID, int]:
    """A product's price on the website store, where its SKU is always the catalog SKU."""
    rows = db.execute(
        select(Product.id, Listing.price_centavos)
        .join(Listing, Listing.sku == Product.sku_base)
        .join(Channel, Channel.id == Listing.channel_id)
        .where(Channel.kind == "shopify")
    ).all()
    return {pid: price for pid, price in rows}


@dataclass
class MatchSummary:
    by_sku: int = 0
    by_similarity: int = 0
    by_llm: int = 0
    proposed: int = 0
    unmatched: int = 0


JudgeFn = Callable[[Listing, list[Candidate]], tuple[UUID | None, float, str, str | None] | None]


def run_matching(
    db: Session, seller_id: UUID, judge: JudgeFn | None = None, use_embeddings: bool = True
) -> MatchSummary:
    decided = set(db.scalars(select(ListingProductMatch.listing_id).where(
        ListingProductMatch.status.in_(("confirmed", "rejected")))).all())
    products = list(db.scalars(select(Product)).all())
    by_sku = {p.sku_base.upper(): p for p in products}
    listings = [li for li in db.scalars(
        select(Listing).join(Channel, Channel.id == Listing.channel_id)
        .where(Channel.kind != "shopify")).all() if li.id not in decided]
    summary = MatchSummary()
    rows = []
    rest = []
    for li in listings:
        p = by_sku.get(clean_sku(li.sku)) if li.sku else None
        if p:
            rows.append(dict(listing_id=li.id, product_id=p.id, confidence=0.99, method="sku",
                             status="confirmed", reason="SKU matches the catalog", candidates=[]))
            summary.by_sku += 1
        else:
            rest.append(li)
    cands = candidates_for(rest, products, reference_prices(db), use_embeddings) if rest else {}
    for li in rest:
        top = cands.get(li.id, [])
        if not top:
            summary.unmatched += 1
            continue
        best = top[0]
        method, route, reason = "similarity", None, f"title similarity {best.score:.2f}"
        product_id: UUID | None = best.product_id
        confidence = best.score
        if best.score < JUDGE_BELOW and judge is not None:
            verdict = judge(li, top)
            if verdict is not None:
                product_id, confidence, reason, route = verdict
                method = "llm"
        status = "confirmed" if product_id and confidence >= AUTO_CONFIRM else "proposed"
        rows.append(dict(listing_id=li.id, product_id=product_id, confidence=round(confidence, 4),
                         method=method, route=route, status=status, reason=reason,
                         candidates=[{"product_id": str(c.product_id), "name": c.name,
                                      "score": c.score} for c in top]))
        if status == "proposed":
            summary.proposed += 1
        elif method == "llm":
            summary.by_llm += 1
        else:
            summary.by_similarity += 1
    for r in rows:
        stmt = pg_insert(ListingProductMatch).values(seller_id=seller_id, **r)
        db.execute(stmt.on_conflict_do_update(
            index_elements=["listing_id"],
            set_={k: stmt.excluded[k] for k in r if k != "listing_id"},
        ))
    return summary

