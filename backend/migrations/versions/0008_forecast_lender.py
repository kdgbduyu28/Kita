"""Forecasts, lender share links and views, capacity rules.

Revision ID: 0008
"""

import sys
from pathlib import Path

import sqlalchemy as sa
from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

from kita.rules_data import RULES  # noqa: E402

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None



def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.forecasts (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          channel_id uuid REFERENCES kita.channels(id) ON DELETE CASCADE,
          week_start date NOT NULL,
          p10 bigint NOT NULL,
          p50 bigint NOT NULL,
          p90 bigint NOT NULL,
          model varchar(40) NOT NULL,
          mape double precision,
          computed_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_forecasts_seller ON kita.forecasts(seller_id, week_start);
        CREATE TABLE kita.share_links (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          token_hash bytea NOT NULL UNIQUE,
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          label varchar(120) NOT NULL,
          months integer NOT NULL DEFAULT 6 CHECK (months BETWEEN 3 AND 12),
          include_forecast boolean NOT NULL DEFAULT true,
          expires_at timestamptz NOT NULL,
          revoked boolean NOT NULL DEFAULT false,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE kita.share_views (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          link_id uuid NOT NULL REFERENCES kita.share_links(id) ON DELETE CASCADE,
          viewed_at timestamptz NOT NULL DEFAULT now(),
          ip_hash varchar(64),
          user_agent varchar(200),
          format varchar(5) NOT NULL DEFAULT 'json'
        );
        """
    )
    enable_seller_rls("forecasts")
    # Looked up by token before any seller scope exists (like sessions), so RLS isn't forced.
    enable_seller_rls("share_links", force=False)
    enable_seller_rls("share_views", force=False)
    rules = sa.table("rules", sa.column("key"), sa.column("value"), sa.column("effective_from"),
                     sa.column("note"), sa.column("illustrative"), schema="kita")
    op.bulk_insert(rules, [
        {"key": r.key, "value": r.value, "effective_from": r.effective_from, "note": r.note,
         "illustrative": r.illustrative}
        for r in RULES if r.key.startswith("capacity.")
    ])


def downgrade() -> None:
    op.execute("DROP TABLE kita.share_views, kita.share_links, kita.forecasts")
    op.execute("DELETE FROM kita.rules WHERE key LIKE 'capacity.%'")
