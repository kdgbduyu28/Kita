"""One small interface in front of every model provider (Ollama, Gemini, Claude)."""

from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    outcome = "error"


class ProviderUnavailable(LLMError):
    outcome = "error"


class RateLimited(LLMError):
    outcome = "rate_limited"


class InvalidOutput(LLMError):
    outcome = "invalid"


class Refused(LLMError):
    outcome = "refused"


@dataclass(frozen=True)
class LLMResult[V]:
    value: V
    input_tokens: int
    output_tokens: int
    latency_ms: int


class LLMProvider(Protocol):
    name: str
    model: str

    def complete_json(
        self, *, system: str, prompt: str, schema: type[T], images: list[bytes] | None = None
    ) -> LLMResult[T]:
        """`images` are PNG page images, for providers that can see them."""
        ...


def strict_schema(model: type[BaseModel]) -> dict[str, Any]:
    """A JSON schema strict enough for constrained decoding: refs inlined, every property
    required, no additional properties."""
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})

    def walk(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            out = {k: walk(v) for k, v in node.items() if k not in ("title", "default")}
            if out.get("type") == "object" and "properties" in out:
                out["required"] = list(out["properties"])
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    result: dict[str, Any] = walk(raw)
    return result


def parse_json_as(schema: type[T], text: str) -> T:  # noqa: UP047
    try:
        return schema.model_validate_json(text)
    except ValueError as exc:
        raise InvalidOutput(f"model output didn't match {schema.__name__}") from exc
