"""BIR Form 2307 certificates.

Revision ID: 0006
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.tax_certificates (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          channel_id uuid REFERENCES kita.channels(id) ON DELETE SET NULL,
          period varchar(7) CHECK (period ~ '^[0-9]{4}-Q[1-4]$'),
          payor_name varchar(200),
          payor_tin varchar(20),
          payee_tin varchar(20),
          income_payment_centavos bigint,
          tax_withheld_centavos bigint,
          atc varchar(10),
          filename varchar(300) NOT NULL,
          sha256 varchar(64) NOT NULL,
          content bytea NOT NULL,
          extraction jsonb NOT NULL DEFAULT '{}',
          method varchar(10) NOT NULL CHECK (method IN ('llm', 'sample', 'manual')),
          route varchar(80),
          status varchar(15) NOT NULL DEFAULT 'needs_review'
            CHECK (status IN ('needs_review', 'confirmed')),
          created_at timestamptz NOT NULL DEFAULT now(),
          CONSTRAINT uq_tax_certificates_seller_id UNIQUE (seller_id, sha256)
        );
        CREATE INDEX ix_tax_certificates_seller_period ON kita.tax_certificates(seller_id, period);
        """
    )
    enable_seller_rls("tax_certificates")


def downgrade() -> None:
    op.execute("DROP TABLE kita.tax_certificates")
