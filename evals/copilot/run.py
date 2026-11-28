"""Copilot eval on the demo seller: answers must contain the right amount and no unchecked ones.

    make eval FEATURE=copilot ROUTE=ollama:qwen3:8b
Needs a migrated database with the demo seeded and the corpus ingested. Expected answers are
computed by SQL from the same ledger, so the grade doesn't depend on the model.
"""

import argparse
import os

from sqlalchemy import func, select

from evals.harness import RESULTS, EvalCase, EvalResult, run_eval, score_table
from kita.ai.router import Route
from kita.copilot.agent import CopilotAnswer, amounts_in, answer
from kita.db import seller_session, system_session
from kita.models import Channel, ExceptionRow, MoneyEvent, Seller
from kita.money import format_php


def demo_seller():  # type: ignore[no-untyped-def]
    with system_session() as db:
        return db.scalar(select(Seller.id).where(Seller.slug == "lakbay-bags"))


def build_cases() -> list[EvalCase]:
    sid = demo_seller()
    cases = []
    with seller_session(sid) as db:
        def total(kind: str, type_: str, month: str) -> int:
            return -int(db.scalar(
                select(func.coalesce(func.sum(MoneyEvent.amount_centavos), 0))
                .join(Channel, Channel.id == MoneyEvent.channel_id)
                .where(Channel.kind == kind, MoneyEvent.type == type_,
                       func.to_char(MoneyEvent.occurred_on, "YYYY-MM") == month)) or 0)

        for kind, name in (("shopee", "Shopee"), ("lazada", "Lazada"), ("tiktok", "TikTok Shop")):
            for month in ("2026-10", "2026-11"):
                cases.append(EvalCase(f"commission-{kind}-{month}",
                                      f"How much commission did {name} charge me in {month}?",
                                      {"amount": total(kind, "commission", month)}))
                cases.append(EvalCase(f"wht-{kind}-{month}",
                                      f"How much tax did {name} withhold from me in {month}?",
                                      {"amount": total(kind, "withholding_tax", month)}))
        short = db.scalar(select(ExceptionRow).where(ExceptionRow.kind == "payout_mismatch"))
        if short:
            cases.append(EvalCase("short-payout", "Which payout was short, and by how much?",
                                  {"amount": short.amount_centavos}))
    return cases


def make_solver(route: str):  # type: ignore[no-untyped-def]
    provider_name, model = route.split(":", 1)
    if provider_name == "ollama":
        from kita.ai.providers.ollama import OllamaProvider

        p = OllamaProvider(model, os.environ.get("KITA_OLLAMA_URL", "http://localhost:11434"))
    elif provider_name == "gemini":
        from kita.ai.providers.gemini import GeminiProvider

        p = GeminiProvider(os.environ["KITA_GEMINI_API_KEY"], model)
    else:
        from kita.ai.providers.claude import ClaudeProvider

        p = ClaudeProvider(os.environ["ANTHROPIC_API_KEY"], model)
    sid = demo_seller()

    def solve(case: EvalCase) -> CopilotAnswer:
        with seller_session(sid) as db:
            return answer(db, case.input, [Route(p, route)], month_hint="2026-11")
    return solve


def grade(case: EvalCase, out: CopilotAnswer) -> EvalResult:
    expected = abs(case.expected["amount"])
    found = expected in amounts_in(out.text)
    clean = not out.unsupported_amounts
    return EvalResult(case.id, (found + clean) / 2, found and clean,
                      {"expected": format_php(expected), "answer": out.text[:300],
                       "unsupported": out.unsupported_amounts, "tool_calls": len(out.steps)})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--route", required=True)
    args = p.parse_args()
    report = run_eval("copilot", args.route, build_cases(), make_solver(args.route), grade)
    print(report.summary())
    (RESULTS / "score-table.md").write_text(score_table())


if __name__ == "__main__":
    main()
