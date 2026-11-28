"""A small eval harness: run cases through a solver, grade them, write results and a summary."""

import json
import statistics
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

RESULTS = Path(__file__).parent / "results"


@dataclass
class EvalCase:
    id: str
    input: Any
    expected: Any


@dataclass
class EvalResult:
    case_id: str
    score: float
    passed: bool
    detail: dict[str, Any] = field(default_factory=dict)
    latency_ms: int = 0
    error: str | None = None


@dataclass
class EvalReport:
    feature: str
    route: str
    when: str
    n: int
    accuracy: float
    pass_rate: float
    p50_latency_ms: int
    errors: int
    results: list[EvalResult]

    def summary(self) -> dict[str, Any]:
        d = asdict(self)
        d.pop("results")
        return d


def run_eval(
    feature: str,
    route: str,
    cases: list[EvalCase],
    solve: Callable[[EvalCase], Any],
    grade: Callable[[EvalCase, Any], EvalResult],
    write: bool = True,
) -> EvalReport:
    results: list[EvalResult] = []
    for case in cases:
        started = time.monotonic()
        try:
            output = solve(case)
        except Exception as exc:  # noqa: BLE001 - a failing case is a result, not a crash
            results.append(EvalResult(case.id, 0.0, False, error=f"{type(exc).__name__}: {exc}",
                                      latency_ms=int((time.monotonic() - started) * 1000)))
            continue
        latency = int((time.monotonic() - started) * 1000)
        r = grade(case, output)
        r.latency_ms = latency
        results.append(r)
    n = len(results) or 1
    report = EvalReport(
        feature=feature,
        route=route,
        when=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        n=len(results),
        accuracy=round(sum(r.score for r in results) / n, 4),
        pass_rate=round(sum(r.passed for r in results) / n, 4),
        p50_latency_ms=int(statistics.median([r.latency_ms for r in results])) if results else 0,
        errors=sum(r.error is not None for r in results),
        results=results,
    )
    if write:
        out = RESULTS / feature
        out.mkdir(parents=True, exist_ok=True)
        safe = route.replace(":", "_").replace("/", "_")
        (out / f"{safe}-{report.when[:10]}.json").write_text(
            json.dumps(asdict(report), indent=2, default=str)
        )
    return report


# List prices per million tokens (input, output) for the cost column. Local and free tiers are ₱0
# to run; the column shows what the same calls would cost on a paid model.
LIST_PRICE_USD = {"claude-opus-5-5": (4.0, 20.0), "claude-sonnet-5-5": (2.0, 10.0),
                  "claude-haiku-5-5": (0.10, 0.50)}


def score_table(feature_dirs: list[Path] | None = None) -> str:
    """Markdown table of the latest result per (feature, route)."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for path in sorted((RESULTS).glob("*/*.json")):
        data = json.loads(path.read_text())
        rows[(data["feature"], data["route"])] = data
    lines = ["| Feature | Route | Cases | Accuracy | Pass rate | p50 latency | Errors |",
             "|---|---|---|---|---|---|---|"]
    for (feature, route), d in sorted(rows.items()):
        lines.append(
            f"| {feature} | {route} | {d['n']} | {d['accuracy']:.1%} | {d['pass_rate']:.1%} "
            f"| {d['p50_latency_ms']} ms | {d['errors']} |"
        )
    return "\n".join(lines) + "\n"
