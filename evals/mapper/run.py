"""Column-mapper eval: 40 generated layout variants with known answers.

    uv run python -m evals.mapper.run --route rules
    uv run python -m evals.mapper.run --route ollama:qwen3:8b
    uv run python -m evals.mapper.run --route gemini:gemini-2.5-flash
    ANTHROPIC_API_KEY=... uv run python -m evals.mapper.run --route claude:claude-opus-5-5
"""

import argparse
import os
import random
from dataclasses import replace
from datetime import date

from evals.harness import EvalCase, EvalResult, run_eval, score_table, RESULTS
from kita.demo.generate import generate
from kita.demo.reports import BASE_LAYOUTS, render, settlement_rows, variant
from kita.imports.importer import RowError, parse_row
from kita.imports.read import read_table
from kita.imports.rules_mapper import rules_mapping
from kita.imports.schema import Mapping, TargetField

N_CASES = 40


def build_cases(seed: int = 11) -> list[EvalCase]:
    truth = generate(7)
    rng = random.Random(seed)
    cases = []
    kinds = ["shopee", "lazada", "tiktok"]
    for i in range(N_CASES):
        kind = kinds[i % 3]
        rows = settlement_rows(truth, kind, date(2026, 10 + i % 2, 1))[:60]
        layout, answer = variant(BASE_LAYOUTS[kind], rng, rows)
        fmt = "xlsx" if i % 4 == 0 else "csv"
        content = render(rows, layout, fmt)
        cases.append(EvalCase(f"{kind}-{i:02d}", {"kind": kind, "content": content,
                                                  "filename": f"v{i}.{fmt}"},
                              {"columns": answer, "negate": sorted(layout.negate)}))
    return cases


def make_solver(route: str):  # type: ignore[no-untyped-def]
    if route == "rules":
        return lambda case: rules_mapping(read_table(case.input["content"], case.input["filename"]))

    from kita.ai.router import Route
    from kita.imports.llm_mapper import llm_mapping

    provider_name, model = route.split(":", 1)
    if provider_name == "ollama":
        from kita.ai.providers.ollama import OllamaProvider

        provider = OllamaProvider(model, os.environ.get("KITA_OLLAMA_URL", "http://localhost:11434"))
    elif provider_name == "gemini":
        from kita.ai.providers.gemini import GeminiProvider

        provider = GeminiProvider(os.environ["KITA_GEMINI_API_KEY"], model)
    elif provider_name == "claude":
        from kita.ai.providers.claude import ClaudeProvider

        provider = ClaudeProvider(os.environ["ANTHROPIC_API_KEY"], model)
    else:
        raise SystemExit(f"unknown route {route}")
    routes = [Route(provider, route)]
    return lambda case: llm_mapping(
        read_table(case.input["content"], case.input["filename"]), case.input["kind"], routes
    )


def grade(case: EvalCase, mapping: Mapping) -> EvalResult:
    expected: dict[TargetField, str | None] = case.expected["columns"]
    right = sum((mapping.get(f).source if mapping.get(f) else None) == h for f, h in expected.items())
    accuracy = right / len(expected)
    table = read_table(case.input["content"], case.input["filename"])
    rejected = 0
    for cells in table.rows:
        try:
            parse_row(cells, table.headers, mapping)
        except RowError:
            rejected += 1
    reconciles = rejected == 0
    return EvalResult(case.id, accuracy, reconciles and accuracy == 1.0,
                      {"column_accuracy": accuracy, "rejected_rows": rejected,
                       "method": mapping.method})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--route", default="rules")
    p.add_argument("--table", action="store_true", help="only rewrite the score table")
    args = p.parse_args()
    if not args.table:
        report = run_eval("mapper", args.route, build_cases(), make_solver(args.route), grade)
        print(report.summary())
    (RESULTS / "score-table.md").write_text(score_table())
    print((RESULTS / "score-table.md").read_text())


if __name__ == "__main__":
    main()
