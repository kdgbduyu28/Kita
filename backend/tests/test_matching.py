import json
from collections.abc import Callable
from uuid import UUID

from sqlalchemy import select

from kita.ai.matcher import make_judge
from kita.ai.router import Route
from kita.db import seller_session
from kita.demo.generate import generate
from kita.demo.reset import reset_demo
from kita.domain.matching import clean_sku, clean_title, run_matching
from kita.models import ListingProductMatch
from tests.ai.fakes import FakeProvider


def test_cleaning() -> None:
    assert clean_sku("lb-tot-cv-001-LZ") == "LB-TOT-CV-001"
    assert clean_title("✨ CANVAS TOTE BAG Black ✨ COD ✓") == "canvas tote bag black"


def test_demo_matching_against_ground_truth(db_url: str) -> None:
    truth = generate(7)
    sid, _ = reset_demo(7)
    expected = {li.id: li.product_id for li in truth.listings}
    with seller_session(sid) as db:
        rows = db.scalars(select(ListingProductMatch)).all()
    confirmed = [m for m in rows if m.status == "confirmed"]
    assert confirmed
    correct = sum(m.product_id == expected[m.listing_id] for m in confirmed)
    assert correct / len(confirmed) >= 0.9  # precision of auto-confirmed matches
    assert all(m.product_id == expected[m.listing_id] for m in rows if m.method == "sku")


def test_rerun_keeps_human_decisions(db_url: str) -> None:
    sid, _ = reset_demo(7)
    with seller_session(sid) as db:
        m = db.scalars(select(ListingProductMatch).where(ListingProductMatch.method != "sku")).first()
        assert m is not None
        m.status, m.method, m.product_id = "rejected", "human", None
        db.flush()
        run_matching(db, sid, use_embeddings=False)
        assert db.get(ListingProductMatch, m.id).status == "rejected"  # type: ignore[union-attr]


def test_judge_choice_out_of_range_falls_through(make_seller: Callable[[str], UUID]) -> None:
    from kita.domain.matching import Candidate
    from kita.models import Listing

    bad = FakeProvider("x", [json.dumps({"choice": 3, "confidence": 0.9, "reason": "r"})] * 2)
    judge = make_judge([Route(bad, "x")])
    cand = Candidate(UUID(int=1), "Canvas Tote (Black)", 0.7, 1.0)
    li = Listing(title="tote", sku="", price_centavos=100)
    assert judge(li, [cand]) is None
