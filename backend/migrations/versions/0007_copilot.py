"""RAG corpus, read-only copilot views, copilot messages, eval candidates and MCP tokens.

Revision ID: 0007
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

# The only data the copilot's SQL tool can read: security-invoker views (so each seller's RLS
# still applies) with no file contents or auth data.
VIEWS = {
    "channels": "SELECT id, kind, display_name, status FROM kita.channels",
    "listings": "SELECT id, channel_id, external_id, title, sku, price_centavos FROM kita.listings",
    "orders": (
        "SELECT id, channel_id, external_id, placed_on, delivered_on, completed_on, status, "
        "payment_method, gross_centavos, platform_voucher_centavos FROM kita.orders"
    ),
    "order_lines": "SELECT id, order_id, listing_id, qty, unit_price_centavos FROM kita.order_lines",
    "money_events": (
        "SELECT id, channel_id, order_id, payout_id, type, amount_centavos, occurred_on "
        "FROM kita.money_events"
    ),
    "payouts": (
        "SELECT id, channel_id, external_id, paid_on, amount_centavos, destination, reference "
        "FROM kita.payouts"
    ),
    "bank_transactions": (
        "SELECT id, account, posted_on, amount_centavos, description FROM kita.bank_transactions"
    ),
    "exceptions": (
        "SELECT id, kind, severity, status, title, amount_centavos, channel_id, detected_on "
        "FROM kita.exceptions"
    ),
    "tax_withholding": (
        "SELECT channel_id, extract(year FROM occurred_on)::int AS year, "
        "extract(quarter FROM occurred_on)::int AS quarter, "
        "-sum(amount_centavos) AS withheld_centavos FROM kita.money_events "
        "WHERE type = 'withholding_tax' GROUP BY 1, 2, 3"
    ),
}
BASE_TABLES = ["channels", "listings", "orders", "order_lines", "money_events", "payouts",
               "bank_transactions", "exceptions"]


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.rag_documents (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          slug varchar(120) NOT NULL UNIQUE,
          title varchar(300) NOT NULL,
          source_url text,
          content_hash varchar(64) NOT NULL,
          updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE kita.rag_chunks (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          document_id uuid NOT NULL REFERENCES kita.rag_documents(id) ON DELETE CASCADE,
          position integer NOT NULL,
          heading text NOT NULL DEFAULT '',
          text text NOT NULL,
          tsv tsvector GENERATED ALWAYS AS (
            setweight(to_tsvector('english', heading), 'A') || to_tsvector('english', text)
          ) STORED,
          embedding vector(384)
        );
        CREATE INDEX ix_rag_chunks_tsv ON kita.rag_chunks USING gin (tsv);
        CREATE INDEX ix_rag_chunks_embedding ON kita.rag_chunks
          USING hnsw (embedding vector_cosine_ops);

        CREATE TABLE kita.copilot_messages (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          user_id uuid NOT NULL REFERENCES kita.users(id) ON DELETE CASCADE,
          question text NOT NULL,
          answer jsonb NOT NULL,
          route varchar(80),
          steps jsonb NOT NULL DEFAULT '[]',
          feedback varchar(4) CHECK (feedback IN ('up', 'down')),
          feedback_note text,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_copilot_messages_seller_day ON kita.copilot_messages(seller_id, created_at);
        CREATE TABLE kita.eval_candidates (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          source varchar(20) NOT NULL
            CHECK (source IN ('copilot', 'mapping', 'certificate', 'explanation')),
          ref_id uuid,
          payload jsonb NOT NULL,
          status varchar(10) NOT NULL DEFAULT 'new' CHECK (status IN ('new', 'accepted', 'rejected')),
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE kita.mcp_tokens (
          token_hash bytea PRIMARY KEY,
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          label varchar(80) NOT NULL DEFAULT 'MCP client',
          revoked boolean NOT NULL DEFAULT false,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        """
    )
    enable_seller_rls("copilot_messages")
    enable_seller_rls("eval_candidates")
    # Looked up by token hash before any seller scope exists, like auth sessions.
    op.execute("REVOKE ALL ON kita.mcp_tokens FROM kita_app, kita_readonly")
    op.execute("GRANT SELECT ON kita.mcp_tokens TO kita_app")
    enable_seller_rls("mcp_tokens", force=False)
    op.execute("REVOKE UPDATE, DELETE ON kita.rag_documents, kita.rag_chunks FROM kita_app")

    # The read-only role may now read only what the copilot views expose.
    op.execute("REVOKE ALL ON ALL TABLES IN SCHEMA kita FROM kita_readonly")
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA kita REVOKE SELECT ON TABLES FROM kita_readonly")
    op.execute("CREATE SCHEMA IF NOT EXISTS copilot")
    op.execute("REVOKE ALL ON SCHEMA copilot FROM PUBLIC")
    op.execute("GRANT USAGE ON SCHEMA copilot TO kita_readonly, kita_app")
    for table in BASE_TABLES:
        op.execute(f"GRANT SELECT ON kita.{table} TO kita_readonly")
    op.execute("GRANT SELECT ON kita.sellers TO kita_readonly")
    for name, sql in VIEWS.items():
        op.execute(f"CREATE VIEW copilot.{name} WITH (security_invoker = true) AS {sql}")
        op.execute(f"GRANT SELECT ON copilot.{name} TO kita_readonly")
    op.execute("GRANT SELECT ON kita.rag_documents, kita.rag_chunks TO kita_readonly")
    op.execute("ALTER ROLE kita_readonly SET search_path = copilot")
    op.execute(
        """
        DO $$
        DECLARE r text;
        BEGIN
          FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = r) THEN
              EXECUTE format('REVOKE ALL ON SCHEMA copilot FROM %I', r);
              EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA copilot FROM %I', r);
            END IF;
          END LOOP;
        END $$;
        """
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA copilot CASCADE")
    op.execute(
        "DROP TABLE kita.mcp_tokens, kita.eval_candidates, kita.copilot_messages, "
        "kita.rag_chunks, kita.rag_documents"
    )
