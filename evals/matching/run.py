"""Product-matching eval against the generator's ground truth.

    make eval FEATURE=matching ROUTE=rules            (SKU + fuzzy titles)
    make eval FEATURE=matching ROUTE=embedding        (SKU + fastembed titles)
    make eval FEATURE=matching ROUTE=ollama:qwen3:8b  (embedding + LLM judge)
Needs a migrated database; it resets the demo seller first.
"""

import argparse
import os

from sqlalchemy import select

from evals.harness import RESULTS, EvalCase, EvalResult, run_eval, score_table
from kita.db import seller_session
from kita.demo.generate import generate
from kita.demo.reset import reset_demo
from kita.domain.matching import run_matching
from kita.models import ListingProductMatch


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--route", default="rules")
    args = p.parse_args()
    truth = generate(7)
    expected = {li.id: li.product_id for li in truth.listings}
    sid, _ = reset_demo(7)
    judge = None
    if ":" in args.route:
        from kita.ai.matcher import make_judge
        from kita.ai.providers.ollama import OllamaProvider
        from kita.ai.router import Route

        name, model = args.route.split(":", 1)
        provider = OllamaProvider(model, os.environ.get("KITA_OLLAMA_URL", "http://localhost:11434"))
        judge = make_judge([Route(provider, args.route)])
    with seller_session(sid) as db:
        db.execute(ListingProductMatch.__table__.delete())
        run_matching(db, sid, judge=judge, use_embeddings=args.route != "rules")
        rows = db.scalars(select(ListingProductMatch)).all()
        cases = [EvalCase(str(m.listing_id), m, expected[m.listing_id]) for m in rows]

    def grade(case: EvalCase, m: ListingProductMatch) -> EvalResult:
        right = m.product_id == case.expected
        auto = m.status == "confirmed"
        return EvalResult(case.id, 1.0 if right else 0.0, right and auto,
                          {"method": m.method, "auto_confirmed": auto, "confidence": m.confidence})

    report = run_eval("matching", args.route, cases, lambda c: c.input, grade)
    auto = [r for r in report.results if r.detail["auto_confirmed"]]
    precision = sum(r.score for r in auto) / len(auto) if auto else 0
    print({**report.summary(), "auto_confirm_precision": round(precision, 4),
           "auto_confirm_rate": round(len(auto) / max(1, len(report.results)), 4)})
    (RESULTS / "score-table.md").write_text(score_table())


if __name__ == "__main__":
    main()
