"""Jobs, sync runs, channel credentials and cursors.

Revision ID: 0010
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        ALTER TABLE kita.channels ADD COLUMN credentials text;
        ALTER TABLE kita.channels ADD COLUMN sync_cursor jsonb NOT NULL DEFAULT '{}';
        ALTER TABLE kita.channels ADD COLUMN last_synced_at timestamptz;
        ALTER TABLE kita.channels ADD COLUMN last_error text;

        CREATE TABLE kita.jobs (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          seller_id uuid REFERENCES kita.sellers(id) ON DELETE CASCADE,
          kind varchar(40) NOT NULL,
          payload jsonb NOT NULL DEFAULT '{}',
          status varchar(10) NOT NULL DEFAULT 'queued'
            CHECK (status IN ('queued', 'running', 'done', 'failed')),
          attempts integer NOT NULL DEFAULT 0,
          run_after timestamptz NOT NULL DEFAULT now(),
          last_error text,
          created_at timestamptz NOT NULL DEFAULT now(),
          finished_at timestamptz
        );
        CREATE INDEX ix_jobs_queue ON kita.jobs(status, run_after) WHERE status = 'queued';
        CREATE UNIQUE INDEX uq_jobs_pending_sync ON kita.jobs((payload->>'channel_id'))
          WHERE status IN ('queued', 'running') AND kind = 'sync_channel';

        CREATE TABLE kita.sync_runs (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          channel_id uuid NOT NULL REFERENCES kita.channels(id) ON DELETE CASCADE,
          started_at timestamptz NOT NULL DEFAULT now(),
          finished_at timestamptz,
          status varchar(10) NOT NULL DEFAULT 'running'
            CHECK (status IN ('running', 'ok', 'failed')),
          pages integer NOT NULL DEFAULT 0,
          fetched integer NOT NULL DEFAULT 0,
          created integer NOT NULL DEFAULT 0,
          duplicates integer NOT NULL DEFAULT 0,
          retries integer NOT NULL DEFAULT 0,
          error text,
          cursor_before jsonb,
          cursor_after jsonb
        );
        CREATE INDEX ix_sync_runs_channel ON kita.sync_runs(channel_id, started_at DESC);
        """
    )
    # Jobs are claimed by the worker before any seller scope exists.
    op.execute("REVOKE ALL ON kita.jobs FROM kita_app, kita_readonly")
    enable_seller_rls("sync_runs")
    # The copilot's read-only role must never see credentials.
    op.execute("REVOKE SELECT ON kita.channels FROM kita_readonly")
    op.execute("GRANT SELECT (id, seller_id, kind, display_name, status, created_at) "
               "ON kita.channels TO kita_readonly")


def downgrade() -> None:
    op.execute("DROP TABLE kita.sync_runs, kita.jobs")
    op.execute("ALTER TABLE kita.channels DROP COLUMN credentials, DROP COLUMN sync_cursor, "
               "DROP COLUMN last_synced_at, DROP COLUMN last_error")
