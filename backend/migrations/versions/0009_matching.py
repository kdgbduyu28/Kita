"""Listing-to-product matches.

Revision ID: 0009
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.listing_product_matches (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          listing_id uuid NOT NULL UNIQUE REFERENCES kita.listings(id) ON DELETE CASCADE,
          product_id uuid REFERENCES kita.products(id) ON DELETE CASCADE,
          confidence double precision NOT NULL,
          method varchar(10) NOT NULL CHECK (method IN ('sku', 'similarity', 'llm', 'human')),
          route varchar(80),
          status varchar(10) NOT NULL CHECK (status IN ('proposed', 'confirmed', 'rejected')),
          reason text,
          candidates jsonb NOT NULL DEFAULT '[]',
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_listing_product_matches_product ON kita.listing_product_matches(product_id);
        ALTER TABLE kita.eval_candidates DROP CONSTRAINT IF EXISTS eval_candidates_source_check;
        ALTER TABLE kita.eval_candidates ADD CONSTRAINT eval_candidates_source_check
          CHECK (source IN ('copilot', 'mapping', 'certificate', 'explanation', 'matching'));
        """
    )
    enable_seller_rls("listing_product_matches")


def downgrade() -> None:
    op.execute("DROP TABLE kita.listing_product_matches")
