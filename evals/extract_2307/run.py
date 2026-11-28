"""2307 extraction eval: 12 generated certificates with known values.

    make eval FEATURE=extract_2307 ROUTE=ollama:qwen2.5vl:7b
"""

import argparse
import os
import random

from evals.harness import RESULTS, EvalCase, EvalResult, run_eval, score_table
from kita.ai.extract_2307 import CertificateFields, extract_certificate
from kita.ai.router import Route
from kita.demo.certificates import CertificateFacts, render_certificate

PAYORS = [("Sample Marketplace A (demo)", "000-111-222-00000"),
          ("Sample Marketplace B Corp. (demo)", "000-333-444-00000"),
          ("Sample Digital Payments Inc. (demo)", "000-777-888-00000")]
FIELDS = ("period", "payor_tin", "payee_tin", "income_payment_centavos", "tax_withheld_centavos")


def build_cases(seed: int = 5) -> list[EvalCase]:
    rng = random.Random(seed)
    cases = []
    for i in range(12):
        name, tin = rng.choice(PAYORS)
        tax = rng.randint(500, 900_000)
        period = f"{rng.choice([2024, 2025, 2026])}-Q{rng.randint(1, 4)}"
        f = CertificateFacts("shopee", period, name, tin, "Demo Seller", "123-456-789-00000",
                             tax * 100, tax)
        cases.append(EvalCase(f"cert-{i:02d}", render_certificate(f),
                              {"period": period, "payor_tin": tin, "payee_tin": f.payee_tin,
                               "income_payment_centavos": tax * 100, "tax_withheld_centavos": tax}))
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
    routes = [Route(p, route)]
    return lambda case: extract_certificate(case.input, routes)[0]


def grade(case: EvalCase, out: CertificateFields) -> EvalResult:
    right = {f: getattr(out, f) == case.expected[f] for f in FIELDS}
    score = sum(right.values()) / len(FIELDS)
    return EvalResult(case.id, score, all(right.values()), {"fields": right})


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--route", required=True)
    args = p.parse_args()
    report = run_eval("extract_2307", args.route, build_cases(), make_solver(args.route), grade)
    print(report.summary())
    (RESULTS / "score-table.md").write_text(score_table())


if __name__ == "__main__":
    main()
