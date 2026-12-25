"""One TikTok Shop sync job: renew the token, then read page by page in short transactions."""

import time
from collections.abc import Callable
from datetime import UTC, datetime
from uuid import UUID

import httpx

from kita.config import get_settings
from kita.connectors.base import ConnectorError, RetryableError
from kita.connectors.settlements import lock_channel
from kita.connectors.sync import MAX_PAGES, sync_channel
from kita.connectors.tiktok import ReconnectNeeded, TikTokConnector, TokenRejected
from kita.connectors.tiktok_auth import fresh_credentials
from kita.db import seller_session
from kita.models import SyncRun
from kita.models.enums import RECONNECT

MAX_ROUNDS = 6  # of MAX_PAGES each; a longer history continues at the next sync


def _record_failure(seller_id: UUID, channel_id: UUID, message: str, *, reconnect: bool,
                    new_run: bool) -> None:
    with seller_session(seller_id) as db:
        channel = lock_channel(db, channel_id)
        if channel is None or not channel.credentials:
            return
        channel.last_error = message
        if reconnect:
            channel.status = RECONNECT
        if new_run:
            db.add(SyncRun(seller_id=seller_id, channel_id=channel_id, status="failed",
                           error=message, finished_at=datetime.now(UTC),
                           cursor_before=dict(channel.sync_cursor or {}),
                           cursor_after=dict(channel.sync_cursor or {})))


def sync_tiktok(
    seller_id: UUID, channel_id: UUID, *, client: httpx.Client | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Raises only for failures worth retrying soon; the rest are recorded for the seller."""
    rejected: str | None = None
    for _ in range(MAX_ROUNDS):
        try:
            creds = fresh_credentials(seller_id, channel_id, rejected=rejected, client=client)
        except (ConnectorError, RetryableError) as exc:
            gone = isinstance(exc, ReconnectNeeded)
            _record_failure(seller_id, channel_id, str(exc), reconnect=gone, new_run=True)
            if gone:
                return
            raise RuntimeError(str(exc)) from None
        if creds is None:
            return  # disconnected meanwhile
        s = get_settings()
        connector = TikTokConnector(s.tiktok_app_key, s.tiktok_app_secret, creds, client)
        with seller_session(seller_id) as db:
            channel = lock_channel(db, channel_id)
            if channel is None or not channel.credentials:
                return
            run = sync_channel(db, channel, connector, sleep=sleep)
            if run.status == "ok":
                channel.status = "active"
        if run.status == "ok":
            if run.pages < MAX_PAGES:
                return
            rejected = None
            continue
        failure = connector.failure
        if isinstance(failure, TokenRejected) and rejected is None:
            rejected = creds["access_token"]  # renew it once, then carry on from the cursor
            continue
        if isinstance(failure, ReconnectNeeded | TokenRejected):
            message = str(failure)
            if not message.startswith("Reconnect needed"):
                message = f"Reconnect needed: {message}"
            _record_failure(seller_id, channel_id, message, reconnect=True, new_run=False)
            return
        raise RuntimeError(run.error or "sync failed")
