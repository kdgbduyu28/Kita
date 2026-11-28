"""Schema, roles and tenancy tables.

Revision ID: 0001
"""

import sys
from pathlib import Path

from alembic import op

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rls import enable_seller_rls  # noqa: E402

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute(
        """
        DO $$
        BEGIN
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'kita_app') THEN
            CREATE ROLE kita_app NOLOGIN;
          END IF;
          IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'kita_readonly') THEN
            CREATE ROLE kita_readonly NOLOGIN;
          END IF;
        END $$;
        """
    )
    op.execute("GRANT kita_app TO CURRENT_USER")
    op.execute("GRANT kita_readonly TO CURRENT_USER")
    op.execute("GRANT USAGE ON SCHEMA kita TO kita_app, kita_readonly")
    op.execute("ALTER ROLE kita_app SET search_path = kita, public")
    op.execute("ALTER ROLE kita_readonly SET search_path = kita, public")
    op.execute(
        "ALTER DEFAULT PRIVILEGES IN SCHEMA kita "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO kita_app"
    )
    op.execute("ALTER DEFAULT PRIVILEGES IN SCHEMA kita GRANT SELECT ON TABLES TO kita_readonly")
    # Supabase exposes schemas to these roles through its Data API. Kita's schema is never exposed.
    op.execute(
        """
        DO $$
        DECLARE r text;
        BEGIN
          FOREACH r IN ARRAY ARRAY['anon', 'authenticated'] LOOP
            IF EXISTS (SELECT FROM pg_roles WHERE rolname = r) THEN
              EXECUTE format('REVOKE ALL ON SCHEMA kita FROM %I', r);
              EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA kita FROM %I', r);
              EXECUTE format(
                'ALTER DEFAULT PRIVILEGES IN SCHEMA kita REVOKE ALL ON TABLES FROM %I', r);
            END IF;
          END LOOP;
        END $$;
        """
    )

    op.execute(
        """
        CREATE TABLE kita.sellers (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          slug varchar(80) NOT NULL UNIQUE,
          name varchar(200) NOT NULL,
          tin_registered boolean NOT NULL DEFAULT false,
          withholding_exempt boolean NOT NULL DEFAULT false,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE kita.users (
          id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
          seller_id uuid NOT NULL REFERENCES kita.sellers(id) ON DELETE CASCADE,
          email varchar(320) NOT NULL UNIQUE,
          password_hash text NOT NULL,
          is_demo boolean NOT NULL DEFAULT false,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE TABLE kita.auth_sessions (
          token_hash bytea PRIMARY KEY,
          user_id uuid NOT NULL REFERENCES kita.users(id) ON DELETE CASCADE,
          csrf_token text NOT NULL,
          expires_at timestamptz NOT NULL,
          created_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_auth_sessions_user_id ON kita.auth_sessions(user_id);
        """
    )
    # Auth tables are read only by the auth code (system sessions), never by app roles.
    op.execute("REVOKE ALL ON kita.users, kita.auth_sessions FROM kita_app, kita_readonly")
    op.execute("REVOKE INSERT, UPDATE, DELETE ON kita.sellers FROM kita_app")
    # Not forced: auth and seeding read sellers as the owner; kita_app sees only its own row.
    enable_seller_rls("sellers", column="id", force=False)


def downgrade() -> None:
    op.execute("DROP TABLE kita.auth_sessions, kita.users, kita.sellers")
