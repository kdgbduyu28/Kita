"""Exceptions queue and payout-to-deposit matches.

Revision ID: 0005
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.exceptions (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          kind varchar(40) NOT NULL,
          key varchar(200) NOT NULL,
          severity varchar(10) NOT NULL CHECK (severity IN ('high', 'medium', 'low')),
          status varchar(10) NOT NULL DEFAULT 'open'
            CHECK (status IN ('open', 'resolved', 'ignored')),
          title varchar(300) NOT NULL,
          amount_centavos bigint NOT NULL DEFAULT 0,
          channel_id uuid REFERENCES kita.channels(id) ON DELETE CASCADE,
          evidence jsonb NOT NULL DEFAULT '{}',
          explanation text,
          explanation_method varchar(10) CHECK (explanation_method IN ('template', 'llm')),
          explanation_route varchar(80),
          detected_on date NOT NULL,
          resolved_at timestamptz,
          resolution_note text,
          created_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uq_exceptions_seller_id UNIQUE (seller_id, kind, key)
        );
        CREATE INDEX ix_exceptions_seller_status ON kita.exceptions(seller_id, status);
        CREATE TABLE kita.payout_deposit_matches (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          payout_id uuid NOT NULL UNIQUE REFERENCES kita.payouts(id) ON DELETE CASCADE,
          bank_txn_id uuid NOT NULL REFERENCES kita.bank_transactions(id) ON DELETE CASCADE,
          method varchar(10) NOT NULL CHECK (method IN ('exact', 'combined')),
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_payout_deposit_matches_bank ON kita.payout_deposit_matches(bank_txn_id);
        """
    )
    enable_seller_rls("exceptions")
    enable_seller_rls("payout_deposit_matches")


def downgrade() -> None:
    op.execute("DROP TABLE kita.payout_deposit_matches, kita.exceptions")
