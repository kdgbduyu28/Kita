"""Versioned fee and tax rules.

Revision ID: 0003
"""

import sqlalchemy as sa
from alembic import op

from kita.rules_data import RULES

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.rules (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          key varchar(120) NOT NULL,
          value numeric(18, 6) NOT NULL,
          effective_from date NOT NULL,
          effective_to date,
          source_url text,
          note text NOT NULL,
          illustrative boolean NOT NULL,
          CONSTRAINT uq_rules_key UNIQUE (key, effective_from)
        )
        """
    )
    # Global reference data: readable by app roles, written only by migrations.
    op.execute("REVOKE INSERT, UPDATE, DELETE ON kita.rules FROM kita_app")
    rules = sa.table(
        "rules",
        sa.column("key"),
        sa.column("value"),
        sa.column("effective_from"),
        sa.column("effective_to"),
        sa.column("source_url"),
        sa.column("note"),
        sa.column("illustrative"),
        schema="kita",
    )
    op.bulk_insert(
        rules,
        [
            {
                "key": r.key,
                "value": r.value,
                "effective_from": r.effective_from,
                "effective_to": r.effective_to,
                "source_url": r.source_url,
                "note": r.note,
                "illustrative": r.illustrative,
            }
            for r in RULES
            if not r.key.startswith("capacity.")  # added later, in 0008
        ],
    )


def downgrade() -> None:
    op.execute("DROP TABLE kita.rules")
