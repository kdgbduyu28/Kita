"""Retrieval eval: does the right guide section come back in the top 5?

    make eval FEATURE=rag ROUTE=hybrid      (also: fts, hybrid-norerank)
Needs a migrated database with the corpus ingested.
"""

import argparse

from evals.harness import RESULTS, EvalCase, EvalResult, run_eval, score_table
from kita.db import system_session
from kita.rag.search import _fts, search

# (question, expected document slug)
QUESTIONS = [
    ("When did the 1% withholding on online sellers start?", "rr-16-2023-withholding"),
    ("How is the withholding tax on my Shopee payout computed?", "rr-16-2023-withholding"),
    ("I earn less than 500k a year, do I still get withheld?", "rr-16-2023-withholding"),
    ("What is a sworn declaration for?", "rr-16-2023-withholding"),
    ("What is BIR Form 2307?", "bir-form-2307"),
    ("What should I check on my certificate of creditable tax?", "bir-form-2307"),
    ("My 2307 amount doesn't match my payouts", "bir-form-2307"),
    ("When does Kita say a certificate is missing?", "bir-form-2307"),
    ("What commission does Lazada take in the demo?", "marketplace-fees"),
    ("Does a platform voucher reduce my money?", "marketplace-fees"),
    ("What does the shipping rebate mean?", "marketplace-fees"),
    ("How much are PayMongo card fees?", "marketplace-fees"),
    ("Why was my payout lower than last week?", "payouts-and-settlement"),
    ("When does Shopee pay out?", "payouts-and-settlement"),
    ("How long until a bank deposit arrives?", "payouts-and-settlement"),
    ("Two payouts came in as one deposit", "payouts-and-settlement"),
    ("COD cash from the courier never reached me", "cod-and-returns"),
    ("What happens when the buyer refuses a COD parcel?", "cod-and-returns"),
    ("Are fees refunded when an item is returned?", "cod-and-returns"),
    ("What does Kita check every time it reconciles?", "kita-reconciliation"),
    ("Does Kita file my taxes?", "kita-reconciliation"),
    ("How does Kita decide a payout is unusual?", "kita-reconciliation"),
    ("What problems are planted in the demo?", "kita-demo"),
    ("Who is Lakbay Bags?", "kita-demo"),
]


def build_cases() -> list[EvalCase]:
    return [EvalCase(f"q{i:02d}", q, slug) for i, (q, slug) in enumerate(QUESTIONS)]


def make_solver(route: str):  # type: ignore[no-untyped-def]
    def solve(case: EvalCase) -> list[str]:
        with system_session() as db:
            if route == "fts":
                from kita.models import RagChunk, RagDocument
                from sqlalchemy import select

                ids = _fts(db, case.input)[:5]
                rows = db.execute(select(RagChunk.id, RagDocument.slug).join(
                    RagDocument, RagDocument.id == RagChunk.document_id).where(RagChunk.id.in_(ids))).all()
                by = dict(rows)
                return [by[i] for i in ids if i in by]
            return [p.slug for p in search(db, case.input, k=5, use_rerank=route == "hybrid")]
    return solve


def grade(case: EvalCase, slugs: list[str]) -> EvalResult:
    hit = case.expected in slugs
    rank = slugs.index(case.expected) + 1 if hit else None
    return EvalResult(case.id, 1.0 if hit else 0.0, hit, {"rank": rank, "got": slugs})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--route", default="hybrid", choices=["fts", "hybrid-norerank", "hybrid"])
    args = p.parse_args()
    report = run_eval("rag", args.route, build_cases(), make_solver(args.route), grade)
    print(report.summary())
    (RESULTS / "score-table.md").write_text(score_table())


if __name__ == "__main__":
    main()
