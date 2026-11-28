"""Lakbay Bags' products, each listed on 2-4 channels under channel-specific titles."""

import random

from kita.demo.types import GChannel, GListing, GProduct, IdGen

_STYLES = [
    ("Tote Bag", "TOT", 59900),
    ("Sling Bag", "SLG", 44900),
    ("Backpack", "BPK", 129900),
    ("Belt Bag", "BLT", 39900),
    ("Pouch", "PCH", 24900),
    ("Wallet", "WLT", 34900),
    ("Laptop Sleeve", "LSV", 79900),
    ("Crossbody Bag", "CRB", 69900),
]
_MATERIALS = [
    ("Canvas", "CV"),
    ("Abaca", "AB"),
    ("Faux Leather", "FL"),
    ("Nylon", "NY"),
    ("Denim", "DN"),
]
_COLORS = ["Black", "Olive", "Cream", "Navy", "Terracotta", "Mocha"]
_EXTRAS = ["COD ✓", "Free shipping", "Bestseller", "Unisex", "Water-resistant"]
_FILIPINO = ["bag na pang-araw-araw", "pang-alis", "pang-opisina", "pang-gala"]


def _title(rng: random.Random, kind: str, name: str, color: str) -> str:
    if kind == "shopee":
        return f"{name} - {color} | {rng.choice(_EXTRAS)} 🛍️"
    if kind == "lazada":
        return f"Lakbay {color} {name} ({rng.choice(_FILIPINO)})"
    if kind == "tiktok":
        return f"✨ {name.upper()} {color} ✨ {rng.choice(_EXTRAS)}"
    return f"{name}, {color}"


def _listing_sku(rng: random.Random, kind: str, sku_base: str) -> str:
    """Marketplace SKUs are often blank or the seller's own shorthand: 40% are, in the demo."""
    if kind == "shopify":
        return sku_base
    roll = rng.random()
    if roll < 0.2:
        return ""
    if roll < 0.4:
        return f"{kind[:2].upper()}-{rng.randint(100, 999)}"
    return f"{sku_base}-LZ" if kind == "lazada" else sku_base


def build_catalog(
    rng: random.Random, ids: IdGen, channels: list[GChannel], n_products: int = 40
) -> tuple[list[GProduct], list[GListing]]:
    products: list[GProduct] = []
    listings: list[GListing] = []
    combos = [(s, m) for s in _STYLES for m in _MATERIALS]
    rng.shuffle(combos)
    for n, ((style, scode, base_price), (material, mcode)) in enumerate(combos[:n_products], 1):
        color = rng.choice(_COLORS)
        name = f"{material} {style}"
        sku_base = f"LB-{scode}-{mcode}-{n:03d}"
        product = GProduct(ids("product"), f"{name} ({color})", sku_base)
        products.append(product)
        k = rng.choice([2, 3, 3, 4])
        chosen = [channels[0]] + rng.sample(channels[1:], k - 1)  # always on Shopee
        for ch in chosen:
            price = round(base_price * rng.uniform(0.9, 1.1) / 100) * 100
            listings.append(
                GListing(
                    id=ids("listing"),
                    channel_id=ch.id,
                    product_id=product.id,
                    external_id=f"{ch.kind[:2].upper()}{rng.randint(10**8, 10**9 - 1)}",
                    title=_title(rng, ch.kind, name, color),
                    sku=_listing_sku(rng, ch.kind, sku_base),
                    price_centavos=price,
                )
            )
    return products, listings
