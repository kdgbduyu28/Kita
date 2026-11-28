"""Report imports, saved column mappings, and the LLM call log.

Revision ID: 0004
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.imports (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          channel_id uuid NOT NULL REFERENCES kita.channels(id) ON DELETE CASCADE,
          filename varchar(300) NOT NULL,
          sha256 varchar(64) NOT NULL,
          content bytea NOT NULL,
          source varchar(10) NOT NULL DEFAULT 'upload' CHECK (source IN ('upload', 'sample')),
          status varchar(20) NOT NULL DEFAULT 'needs_review'
            CHECK (status IN ('needs_review', 'ready', 'imported', 'failed')),
          mapping jsonb,
          rows_total integer NOT NULL DEFAULT 0,
          rows_imported integer NOT NULL DEFAULT 0,
          rows_rejected integer NOT NULL DEFAULT 0,
          rejected jsonb NOT NULL DEFAULT '[]',
          error text,
          created_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uq_imports_seller_id UNIQUE (seller_id, sha256)
        );
        CREATE INDEX ix_imports_seller_id ON kita.imports(seller_id);
        CREATE TABLE kita.column_mappings (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          channel_kind varchar(20) NOT NULL,
          fingerprint varchar(64) NOT NULL,
          mapping jsonb NOT NULL,
          confirmed boolean NOT NULL DEFAULT false,
          CONSTRAINT uq_column_mappings_seller_id UNIQUE (seller_id, channel_kind, fingerprint)
        );
        CREATE TABLE kita.llm_calls (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          task varchar(40) NOT NULL,
          provider varchar(20) NOT NULL,
          model varchar(80) NOT NULL,
          prompt_version varchar(20) NOT NULL,
          input_tokens integer NOT NULL DEFAULT 0,
          output_tokens integer NOT NULL DEFAULT 0,
          latency_ms integer NOT NULL DEFAULT 0,
          outcome varchar(20) NOT NULL
            CHECK (outcome IN ('ok', 'invalid', 'error', 'rate_limited', 'refused')),
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_llm_calls_created_at ON kita.llm_calls(created_at);
        """
    )
    enable_seller_rls("imports")
    enable_seller_rls("column_mappings")
    # The call log is write-only for the app: metadata in, nothing read back per request.
    op.execute("REVOKE SELECT, UPDATE, DELETE ON kita.llm_calls FROM kita_app, kita_readonly")


def downgrade() -> None:
    op.execute("DROP TABLE kita.llm_calls, kita.column_mappings, kita.imports")
