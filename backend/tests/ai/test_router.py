import pytest
from pydantic import BaseModel

from kita.ai.llm import InvalidOutput, RateLimited, strict_schema
from kita.ai.router import AllRoutesFailed, Route, run_task
from tests.ai.fakes import FakeProvider, null_log


class Answer(BaseModel):
    value: int


def _run(routes, **kw):  # type: ignore[no-untyped-def]
    calls, log = null_log()
    out = run_task("t", routes, system="s", prompt="p", schema=Answer, prompt_version="v1", log=log, **kw)
    return out, calls


def test_first_route_answers() -> None:
    (value, label), calls = _run([Route(FakeProvider("a", ['{"value": 1}']), "a")])
    assert value.value == 1 and label == "a"
    assert [c["outcome"] for c in calls] == ["ok"]


def test_invalid_json_retries_once_then_falls_back() -> None:
    bad = FakeProvider("a", ["not json", '{"nope": 2}'])
    good = FakeProvider("b", ['{"value": 3}'])
    (value, label), calls = _run([Route(bad, "a"), Route(good, "b")])
    assert (value.value, label, bad.calls) == (3, "b", 2)
    assert [c["outcome"] for c in calls] == ["invalid", "invalid", "ok"]


def test_rate_limit_moves_on_without_retry() -> None:
    limited = FakeProvider("a", [RateLimited("429")])
    good = FakeProvider("b", ['{"value": 4}'])
    (value, _), calls = _run([Route(limited, "a"), Route(good, "b")])
    assert value.value == 4 and limited.calls == 1
    assert calls[0]["outcome"] == "rate_limited"


def test_validate_hook_rejects_answer() -> None:
    def no_negatives(a: Answer) -> None:
        if a.value < 0:
            raise InvalidOutput("negative")

    p = FakeProvider("a", ['{"value": -1}', '{"value": 5}'])
    (value, _), _ = _run([Route(p, "a")], validate=no_negatives)
    assert value.value == 5


def test_all_routes_failing_raises() -> None:
    with pytest.raises(AllRoutesFailed):
        _run([Route(FakeProvider("a", [RateLimited("x")]), "a")])
    with pytest.raises(AllRoutesFailed):
        _run([])


def test_strict_schema_requires_everything() -> None:
    class Inner(BaseModel):
        x: int
        y: str | None = None

    class Outer(BaseModel):
        items: list[Inner]

    s = strict_schema(Outer)
    item = s["properties"]["items"]["items"]
    assert item["required"] == ["x", "y"] and item["additionalProperties"] is False
    assert "$defs" not in s
