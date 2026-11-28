import json

from sqlalchemy import select

from kita.ai.explainer import TEMPLATES, explain, template_explanation
from kita.ai.router import Route
from kita.db import seller_session
from kita.demo.reset import reset_demo
from kita.models.recon import ExceptionRow
from tests.ai.fakes import FakeProvider


def test_templates_fill_without_errors() -> None:
    assert "Kita found" in template_explanation("unknown_kind", {})
    assert "Kita found" in template_explanation("payout_mismatch", {"channel": "x"})
    assert set(TEMPLATES) >= {"payout_mismatch", "stuck_cod", "duplicate_fee"}


def test_llm_must_cite_only_evidence_ids(db_url: str) -> None:
    seller_id, _ = reset_demo(7)
    with seller_session(seller_id) as db:
        exc = db.scalars(select(ExceptionRow).where(ExceptionRow.kind == "payout_mismatch")).one()
        pid = exc.evidence["payout_ids"][0]

        def answer(ids: list[str]) -> str:
            return json.dumps({"summary": "s", "likely_cause": "c", "suggested_action": "a", "cited_ids": ids})

        liar = FakeProvider("liar", [answer(["00000000-0000-0000-0000-000000000000"])] * 2)
        honest = FakeProvider("honest", [answer([pid])])
        result, label = explain(db, exc, [Route(liar, "liar"), Route(honest, "honest")])
        assert label == "honest" and result.cited_ids == [pid]
