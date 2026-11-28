import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from evals.harness import EvalCase, EvalResult, run_eval  # noqa: E402
from evals.mapper.run import build_cases, grade, make_solver  # noqa: E402


def test_harness_counts_errors_as_failed_cases() -> None:
    cases = [EvalCase("a", 1, 1), EvalCase("b", 2, 2), EvalCase("c", 0, 0)]

    def solve(c: EvalCase) -> int:
        if c.input == 0:
            raise RuntimeError("boom")
        return int(c.input)

    def grade_(c: EvalCase, out: int) -> EvalResult:
        return EvalResult(c.id, float(out == c.expected), out == c.expected)

    report = run_eval("t", "fake", cases, solve, grade_, write=False)
    assert (report.n, report.errors, report.pass_rate) == (3, 1, round(2 / 3, 4))


def test_mapper_eval_runs_on_rules_baseline() -> None:
    cases = build_cases()[:6]
    report = run_eval("mapper", "rules", cases, make_solver("rules"), grade, write=False)
    assert report.n == 6 and report.errors == 0
    assert 0 < report.accuracy <= 1
