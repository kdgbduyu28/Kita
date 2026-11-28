from alembic import context
from sqlalchemy import create_engine, text

from kita.config import get_settings
from kita.models import Base
from kita.models.base import SCHEMA

url = context.config.get_main_option("sqlalchemy.url") or get_settings().database_url


def run_migrations_online() -> None:
    engine = create_engine(url, connect_args={"prepare_threshold": None})
    with engine.connect() as connection:
        # The version table lives in our schema, so the schema must exist first.
        connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        connection.commit()
        context.configure(
            connection=connection,
            target_metadata=Base.metadata,
            version_table_schema=SCHEMA,
            include_schemas=True,
        )
        with context.begin_transaction():
            context.run_migrations()


run_migrations_online()
