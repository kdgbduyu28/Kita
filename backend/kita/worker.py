"""The job queue: Postgres `FOR UPDATE SKIP LOCKED`, exponential backoff, no Redis.

    uv run python -m kita.worker        # run as its own process
or set KITA_WORKER=inprocess to run the loop in a thread of the API process.
"""

import logging
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from kita.db import seller_session, system_session
from kita.models import Channel, Job

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
SYNC_EVERY = timedelta(hours=6)
LIVE_KINDS = ("paymongo", "xendit", "shopify")


def enqueue_sync(seller_id: UUID, channel_id: UUID) -> bool:
    """Queue a sync unless one is already queued or running for that channel."""
    with system_session() as db:
        r = db.execute(pg_insert(Job).values(
            seller_id=seller_id, kind="sync_channel", payload={"channel_id": str(channel_id)},
        ).on_conflict_do_nothing().returning(Job.id))
        return r.scalar() is not None


def enqueue_due_syncs(now: datetime | None = None) -> int:
    now = now or datetime.now(UTC)
    with system_session() as db:
        due = db.execute(select(Channel.seller_id, Channel.id).where(
            Channel.kind.in_(LIVE_KINDS), Channel.credentials.is_not(None),
            (Channel.last_synced_at.is_(None)) | (Channel.last_synced_at < now - SYNC_EVERY),
        )).all()
    return sum(enqueue_sync(s, c) for s, c in due)


def claim() -> dict[str, Any] | None:
    with system_session() as db:
        row = db.execute(text(
            """
            UPDATE kita.jobs SET status = 'running', attempts = attempts + 1
            WHERE id = (
              SELECT id FROM kita.jobs WHERE status = 'queued' AND run_after <= now()
              ORDER BY run_after, id FOR UPDATE SKIP LOCKED LIMIT 1)
            RETURNING id, seller_id, kind, payload, attempts
            """
        )).mappings().first()
        return dict(row) if row else None


def finish(job_id: int, ok: bool, error: str | None, attempts: int) -> None:
    with system_session() as db:
        job = db.get(Job, job_id)
        if job is None:
            return
        if ok:
            job.status, job.finished_at = "done", datetime.now(UTC)
        elif attempts >= MAX_ATTEMPTS:
            job.status, job.finished_at, job.last_error = "failed", datetime.now(UTC), error
        else:
            job.status, job.last_error = "queued", error
            job.run_after = datetime.now(UTC) + timedelta(seconds=30 * 2 ** (attempts - 1))


def run_job(job: dict[str, Any]) -> None:
    from kita.connectors.sync import build_connector, sync_channel
    from kita.crypto import decrypt

    if job["kind"] != "sync_channel":
        raise ValueError(f"unknown job kind {job['kind']}")
    with seller_session(job["seller_id"]) as db:
        channel = db.get(Channel, UUID(job["payload"]["channel_id"]))
        if channel is None or not channel.credentials:
            return
        run = sync_channel(db, channel, build_connector(channel.kind, decrypt(channel.credentials)))
    if run.status != "ok":
        raise RuntimeError(run.error or "sync failed")


def drain(max_jobs: int = 20) -> int:
    done = 0
    for _ in range(max_jobs):
        job = claim()
        if job is None:
            break
        try:
            run_job(job)
            finish(job["id"], True, None, job["attempts"])
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the job
            log.warning("job %s failed: %s", job["id"], exc)
            finish(job["id"], False, str(exc)[:1000], job["attempts"])
        done += 1
    return done


def loop(stop: threading.Event, idle_seconds: float = 5) -> None:
    while not stop.is_set():
        try:
            if drain() == 0:
                stop.wait(idle_seconds)
        except Exception:  # noqa: BLE001 - keep the loop alive
            log.exception("worker loop error")
            stop.wait(idle_seconds)


def start_in_process() -> threading.Event:
    stop = threading.Event()
    threading.Thread(target=loop, args=(stop,), daemon=True, name="kita-worker").start()
    return stop


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    stop_event = threading.Event()
    try:
        loop(stop_event)
    except KeyboardInterrupt:
        stop_event.set()
