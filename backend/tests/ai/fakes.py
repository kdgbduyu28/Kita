from collections.abc import Callable
from typing import Any

from kita.ai.llm import LLMResult, T


class FakeProvider:
    """Answers from a script: each item is a JSON string, or an exception to raise."""

    def __init__(self, name: str, script: list[Any], model: str = "fake"):
        self.name = name
        self.model = model
        self.script = list(script)
        self.calls = 0

    def complete_json(
        self, *, system: str, prompt: str, schema: type[T], images: list[bytes] | None = None
    ) -> LLMResult[T]:
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            item = item(prompt)
        from kita.ai.llm import parse_json_as

        return LLMResult(parse_json_as(schema, item), 10, 5, 3)


def null_log() -> tuple[list[dict[str, Any]], Callable[..., None]]:
    calls: list[dict[str, Any]] = []
    return calls, lambda **kw: calls.append(kw)
