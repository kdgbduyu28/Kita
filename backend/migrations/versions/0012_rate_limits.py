"""Rate-limit counters: failed sign-ins and lender report hits.

Revision ID: 0012
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # One row per counted event. Keys are HMACs of the email or IP, never the raw value.
    # Not seller data, so no RLS: only the auth and lender code (system sessions) use it.
    op.execute(
        """
        CREATE TABLE kita.rate_limit_hits (
          id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
          bucket varchar(20) NOT NULL,
          key_hash bytea NOT NULL,
          hit_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_rate_limit_hits_key ON kita.rate_limit_hits(bucket, key_hash, hit_at);
        CREATE INDEX ix_rate_limit_hits_at ON kita.rate_limit_hits(hit_at);
        """
    )
    op.execute("REVOKE ALL ON kita.rate_limit_hits FROM kita_app, kita_readonly")


def downgrade() -> None:
    op.execute("DROP TABLE kita.rate_limit_hits")
