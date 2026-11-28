"""Pick a model per task and fall back down the list on failure or rate limit."""

from collections.abc import Callable
from dataclasses import dataclass

from kita.ai.calllog import log_call
from kita.ai.llm import InvalidOutput, LLMError, LLMProvider, T
from kita.config import get_settings


@dataclass(frozen=True)
class Route:
    provider: LLMProvider
    label: str  # e.g. "ollama:qwen3:8b"


class AllRoutesFailed(Exception):
    def __init__(self, attempts: list[tuple[str, str]]):
        super().__init__("; ".join(f"{r}: {why}" for r, why in attempts) or "no model available")
        self.attempts = attempts


LogFn = Callable[..., None]


def run_task(
    task: str,
    routes: list[Route],
    *,
    system: str,
    prompt: str,
    schema: type[T],
    prompt_version: str,
    validate: Callable[[T], None] | None = None,
    images: list[bytes] | None = None,
    log: LogFn = log_call,
) -> tuple[T, str]:
    """Try each route in order. An invalid answer gets one retry on the same route."""
    attempts: list[tuple[str, str]] = []
    for route in routes:
        for _try in range(2):
            p = route.provider
            try:
                result = p.complete_json(system=system, prompt=prompt, schema=schema,
                                         **({"images": images} if images else {}))
                if validate:
                    validate(result.value)
            except InvalidOutput as exc:
                log(task=task, provider=p.name, model=p.model, prompt_version=prompt_version,
                    outcome=exc.outcome)
                attempts.append((route.label, str(exc)))
                continue
            except LLMError as exc:
                log(task=task, provider=p.name, model=p.model, prompt_version=prompt_version,
                    outcome=exc.outcome)
                attempts.append((route.label, str(exc)))
                break
            log(task=task, provider=p.name, model=p.model, prompt_version=prompt_version,
                outcome="ok", input_tokens=result.input_tokens,
                output_tokens=result.output_tokens, latency_ms=result.latency_ms)
            return result.value, route.label
    raise AllRoutesFailed(attempts)


def routes_for(task: str, *, source: str, claude_key: str | None = None) -> list[Route]:
    """The configured routes for a task, best first.

    Claude only with a caller-supplied key; Ollama when reachable; Gemini only for synthetic
    sample files (its free tier may use inputs).
    """
    from kita.ai.providers.claude import ClaudeProvider
    from kita.ai.providers.gemini import GeminiProvider
    from kita.ai.providers.ollama import OllamaProvider

    s = get_settings()
    routes: list[Route] = []
    if claude_key:
        routes.append(Route(ClaudeProvider(claude_key), "claude:claude-opus-5-5"))
    if s.ollama_url:
        ollama = OllamaProvider(s.ollama_model, s.ollama_url)
        if ollama.is_reachable():
            routes.append(Route(ollama, f"ollama:{s.ollama_model}"))
    if source == "sample" and s.gemini_api_key:
        gemini = GeminiProvider(s.gemini_api_key, s.gemini_model)
        routes.append(Route(gemini, f"gemini:{s.gemini_model}"))
    return routes
