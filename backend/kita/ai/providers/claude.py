"""Claude, only with a key the visitor supplies for this request. The key is never stored."""

import base64
import time

import anthropic

from kita.ai.llm import (
    InvalidOutput,
    LLMResult,
    ProviderUnavailable,
    RateLimited,
    Refused,
    T,
    parse_json_as,
    strict_schema,
)


class ClaudeProvider:
    name = "claude"

    def __init__(self, api_key: str, model: str = "claude-opus-5-5"):
        self.model = model
        self._client = anthropic.Anthropic(api_key=api_key, max_retries=1)

    def complete_json(
        self, *, system: str, prompt: str, schema: type[T], images: list[bytes] | None = None
    ) -> LLMResult[T]:
        started = time.monotonic()
        content: list[dict[str, object]] = [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                         "data": base64.b64encode(img).decode()}}
            for img in images or []
        ]
        content.append({"type": "text", "text": prompt})
        try:
            resp = self._client.beta.messages.create(
                model=self.model,
                max_tokens=16000,
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                system=system,
                messages=[{"role": "user", "content": content}],  # type: ignore[typeddict-item]
                output_config={
                    "effort": "low",
                    "format": {"type": "json_schema", "schema": strict_schema(schema)},
                },
            )
        except anthropic.RateLimitError as exc:
            raise RateLimited("claude rate limit") from exc
        except anthropic.APIStatusError as exc:
            raise ProviderUnavailable(f"claude: HTTP {exc.status_code}") from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderUnavailable("claude: connection failed") from exc
        if resp.stop_reason == "refusal":
            raise Refused("claude declined the request")
        if resp.stop_reason == "max_tokens":
            raise InvalidOutput("claude output was cut off")
        text = next((b.text for b in resp.content if b.type == "text"), "")
        return LLMResult(
            value=parse_json_as(schema, text),
            input_tokens=resp.usage.input_tokens,
            output_tokens=resp.usage.output_tokens,
            latency_ms=int((time.monotonic() - started) * 1000),
        )
