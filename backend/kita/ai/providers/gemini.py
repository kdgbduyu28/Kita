"""Gemini's free API tier. Used only on synthetic sample files, because free-tier inputs may be
used to improve Google's products."""

import time
from typing import Any

from kita.ai.llm import LLMResult, ProviderUnavailable, RateLimited, T, parse_json_as


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str = "gemini-2.5-flash"):
        self.model = model
        self._api_key = api_key

    def complete_json(
        self, *, system: str, prompt: str, schema: type[T], images: list[bytes] | None = None
    ) -> LLMResult[T]:
        from google import genai
        from google.genai import errors, types

        contents: list[Any] = [
            types.Part.from_bytes(data=img, mime_type="image/png") for img in images or []
        ]
        contents.append(prompt)
        started = time.monotonic()
        client = genai.Client(api_key=self._api_key)
        try:
            resp = client.models.generate_content(
                model=self.model,
                contents=contents,
                config={
                    "system_instruction": system,
                    "response_mime_type": "application/json",
                    "response_schema": schema,
                    "temperature": 0,
                },
            )
        except errors.APIError as exc:
            if getattr(exc, "code", None) == 429:
                raise RateLimited("gemini free tier limit reached") from exc
            raise ProviderUnavailable(f"gemini: {exc}") from exc
        except Exception as exc:  # noqa: BLE001 - its HTTP client's errors come out raw
            raise ProviderUnavailable(f"gemini: {type(exc).__name__}") from exc
        usage = resp.usage_metadata
        return LLMResult(
            value=parse_json_as(schema, resp.text or ""),
            input_tokens=int(getattr(usage, "prompt_token_count", 0) or 0),
            output_tokens=int(getattr(usage, "candidates_token_count", 0) or 0),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
