"""Copilot proposals that a seller approves before code applies them.

Revision ID: 0011
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE kita.copilot_proposals (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          message_id uuid NOT NULL REFERENCES kita.copilot_messages(id) ON DELETE CASCADE,
          kind varchar(30) NOT NULL CHECK (kind IN
            ('resolve_exception', 'decide_match', 'create_share_link', 'rerun_reconciliation')),
          args jsonb NOT NULL,
          summary text NOT NULL,
          reason text,
          status varchar(10) NOT NULL DEFAULT 'pending' CHECK (status IN
            ('pending', 'approved', 'rejected', 'expired', 'failed')),
          result jsonb,
          decided_by uuid REFERENCES kita.users(id) ON DELETE SET NULL,
          decided_at timestamptz,
          expires_at timestamptz NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_copilot_proposals_message ON kita.copilot_proposals(message_id);
        CREATE INDEX ix_copilot_proposals_pending ON kita.copilot_proposals(seller_id, status);
        """
    )
    enable_seller_rls("copilot_proposals")
    # 0007 granted only SELECT, but the app creates and revokes MCP tokens.
    op.execute("GRANT INSERT ON kita.mcp_tokens TO kita_app")
    op.execute("GRANT UPDATE (revoked) ON kita.mcp_tokens TO kita_app")


def downgrade() -> None:
    op.execute("REVOKE INSERT, UPDATE ON kita.mcp_tokens FROM kita_app")
    op.execute("DROP TABLE kita.copilot_proposals")
