"""The job queue: Postgres `FOR UPDATE SKIP LOCKED`, exponential backoff, no Redis.

    uv run python -m kita.worker        # run as its own process
or set KITA_WORKER=inprocess to run the loop in a thread of the API process.
"""

import logging
import threading
from datetime import UTC, date, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from kita.config import get_settings
from kita.db import seller_session, system_session
from kita.models import Channel, Job, Seller, User
from kita.models.enums import RECONNECT
from kita.timeutil import manila_today

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 5
SYNC_EVERY = timedelta(hours=6)
LIVE_KINDS = ("paymongo", "xendit", "shopify", "tiktok")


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
            Channel.status != RECONNECT,
            (Channel.last_synced_at.is_(None)) | (Channel.last_synced_at < now - SYNC_EVERY),
        )).all()
    return sum(enqueue_sync(s, c) for s, c in due)


def enqueue_weekly_summaries(today: date | None = None) -> int:
    """Queue last week's summary (Monday to Sunday) once per seller, from Monday on.

    Nothing without a webhook to send it to. The demo is left out: its data resets nightly.
    """
    if not get_settings().webhook_url:
        return 0
    today = today or manila_today()
    week_end = (today - timedelta(days=today.isoweekday())).isoformat()
    with system_session() as db:
        # Two ticks at once must not both find the week unsent.
        db.execute(text("SELECT pg_advisory_xact_lock(hashtext('kita.weekly_summary'))"))
        # A seller who joined after that week ended has no week to report.
        sellers = db.scalars(select(Seller.id).where(
            Seller.created_at < text("CAST(:end AS date) + 1").bindparams(end=week_end),
            Seller.id.in_(select(User.seller_id).where(User.is_demo.is_(False))),
            ~select(Job.id).where(
                Job.seller_id == Seller.id, Job.kind == "weekly_summary",
                Job.payload["week_end"].astext == week_end).exists(),
        )).all()
        db.add_all(Job(seller_id=s, kind="weekly_summary", payload={"week_end": week_end})
                   for s in sellers)
        return len(sellers)


def send_weekly_summary(seller_id: UUID, week_end: date) -> None:
    from kita.domain.weekly import weekly_summary
    from kita.integrations.webhook import send_weekly

    with system_session() as db:
        shop = db.scalar(select(Seller.name).where(Seller.id == seller_id))
    if shop is None:
        return
    with seller_session(seller_id) as db:
        summary = weekly_summary(db, week_end)
    if not summary.quiet and not send_weekly(shop, summary.as_dict()):
        raise RuntimeError("the webhook did not accept the weekly summary")


def requeue_abandoned() -> int:
    """Syncs left running when the server stopped. Until they end, that channel can't sync."""
    with system_session() as db:
        r = db.execute(text(
            """
            UPDATE kita.jobs SET
              status = CASE WHEN attempts < :max THEN 'queued' ELSE 'failed' END,
              finished_at = CASE WHEN attempts < :max THEN NULL ELSE now() END,
              last_error = 'the server stopped during this sync'
            WHERE status = 'running' AND kind = 'sync_channel'
              AND run_after < now() - interval '1 hour'
            RETURNING id
            """
        ), {"max": MAX_ATTEMPTS})
        return len(r.all())


def claim() -> dict[str, Any] | None:
    with system_session() as db:
        row = db.execute(text(
            """
            UPDATE kita.jobs SET status = 'running', attempts = attempts + 1, run_after = now()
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
    from kita.connectors.tiktok_sync import sync_tiktok
    from kita.crypto import decrypt

    if job["kind"] == "weekly_summary":
        send_weekly_summary(job["seller_id"], date.fromisoformat(job["payload"]["week_end"]))
        return
    if job["kind"] != "sync_channel":
        raise ValueError(f"unknown job kind {job['kind']}")
    channel_id = UUID(job["payload"]["channel_id"])
    with seller_session(job["seller_id"]) as db:
        kind = db.scalar(select(Channel.kind).where(Channel.id == channel_id))
    if kind == "tiktok":
        sync_tiktok(job["seller_id"], channel_id)
        return
    with seller_session(job["seller_id"]) as db:
        channel = db.get(Channel, channel_id)
        if channel is None or not channel.credentials:
            return
        run = sync_channel(db, channel, build_connector(channel.kind, decrypt(channel.credentials)))
    if run.status != "ok":
        raise RuntimeError(run.error or "sync failed")


def drain(max_jobs: int = 20) -> int:
    done = 0
    requeue_abandoned()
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
