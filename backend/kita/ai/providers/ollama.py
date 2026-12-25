"""Local models through Ollama's REST API. Free and unlimited; used for development and evals."""

import base64
import time

import httpx

from kita.ai.llm import LLMResult, ProviderUnavailable, T, parse_json_as, strict_schema


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str, base_url: str = "http://localhost:11434", timeout: float = 120):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def is_reachable(self) -> bool:
        try:
            return httpx.get(f"{self.base_url}/api/tags", timeout=1.5).status_code == 200
        except httpx.HTTPError:
            return False

    def complete_json(
        self, *, system: str, prompt: str, schema: type[T], images: list[bytes] | None = None
    ) -> LLMResult[T]:
        started = time.monotonic()
        user: dict[str, object] = {"role": "user", "content": prompt}
        if images:
            user["images"] = [base64.b64encode(i).decode() for i in images]
        try:
            r = httpx.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "stream": False,
                    "format": strict_schema(schema),
                    "options": {"temperature": 0},
                    "messages": [
                        {"role": "system", "content": system},
                        user,
                    ],
                },
                timeout=self.timeout,
            )
            r.raise_for_status()
            body = r.json()
            answer = body["message"]["content"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise ProviderUnavailable(f"ollama: {exc}") from exc
        return LLMResult(
            value=parse_json_as(schema, answer),
            input_tokens=int(body.get("prompt_eval_count", 0)),
            output_tokens=int(body.get("eval_count", 0)),
            latency_ms=int((time.monotonic() - started) * 1000),
        )
