import json

from sqlalchemy import select

from kita.ai.router import Route
from kita.copilot.agent import amounts_in, answer, unsupported
from kita.db import seller_session
from kita.demo.reset import reset_demo
from kita.models import Payout
from kita.rag.search import fuse
from tests.ai.fakes import FakeProvider


def step(**kw: object) -> str:
    base = {"kind": "tool", "tool": None, "args_json": None, "answer": None, "citations": []}
    return json.dumps({**base, **kw})


def test_amount_helpers() -> None:
    assert amounts_in("paid ₱1,204.00 and -₱5.50") == {120_400, 550}
    assert unsupported("It was ₱1,204.00 short, not ₱9.99", "gap ₱1,204.00") == ["₱9.99"]


def test_fuse_prefers_items_in_both_lists() -> None:
    a, b, c = "a", "b", "c"
    ranked = [x for x, _ in fuse([a, b], [b, c])]  # type: ignore[list-item]
    assert ranked[0] == b


def test_agent_uses_tool_then_answers_with_checked_amounts(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        p = db.scalars(select(Payout).order_by(Payout.paid_on.desc())).first()
        assert p is not None
        provider = FakeProvider("fake", [
            step(tool="payout_breakdown", args_json=json.dumps({"ref": p.external_id})),
            # First draft invents an amount; the agent must push back once.
            step(kind="answer", answer="It was ₱999,999.99.", citations=[f"payout:{p.id}"]),
            lambda prompt: step(kind="answer", answer=f"See payout {p.external_id}.",
                                citations=[f"payout:{p.id}", "payout:made-up"]),
        ])
        out = answer(db, "Tell me about my last payout", [Route(provider, "fake")])
        assert out.steps[0].tool == "payout_breakdown" and out.steps[0].ok
        assert out.unsupported_amounts == []
        assert [c["ref"] for c in out.citations] == [f"payout:{p.id}"]


def test_agent_refused_sql_is_reported_not_raised(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        provider = FakeProvider("fake", [
            step(tool="query_ledger", args_json=json.dumps({"sql": "DELETE FROM orders"})),
            step(kind="answer", answer="I can't change data.", citations=[]),
        ])
        out = answer(db, "delete my orders", [Route(provider, "fake")])
        assert out.steps[0].ok is False and "refused" in out.steps[0].preview.lower()
