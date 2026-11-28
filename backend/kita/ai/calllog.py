import logging

from sqlalchemy import insert

from kita.db import SessionLocal
from kita.models import LLMCall

log = logging.getLogger(__name__)


def log_call(
    *, task: str, provider: str, model: str, prompt_version: str, outcome: str,
    input_tokens: int = 0, output_tokens: int = 0, latency_ms: int = 0,
) -> None:
    """Record call metadata in its own transaction. Logging must never break the request."""
    try:
        with SessionLocal() as db, db.begin():
            db.execute(
                insert(LLMCall).values(
                    task=task, provider=provider, model=model, prompt_version=prompt_version,
                    outcome=outcome, input_tokens=input_tokens, output_tokens=output_tokens,
                    latency_ms=latency_ms,
                )
            )
    except Exception:  # noqa: BLE001
        log.exception("could not write llm_calls row")
