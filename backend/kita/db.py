"""Database engine and sessions.

`seller_session` switches to the NOLOGIN role `kita_app` and sets `kita.seller_id` for the
transaction, so Postgres row-level security limits every query to one seller.
`system_session` does neither; it is for auth lookups and seeding only.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from kita.config import get_settings

engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    # Supabase's pooler and prepared statements don't mix; plain queries are fine here.
    connect_args={"prepare_threshold": None},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


@contextmanager
def system_session() -> Iterator[Session]:
    with SessionLocal() as session, session.begin():
        yield session


def enter_seller_scope(session: Session, seller_id: UUID) -> None:
    session.execute(text("SET LOCAL ROLE kita_app"))
    session.execute(
        text("SELECT set_config('kita.seller_id', :sid, true)"), {"sid": str(seller_id)}
    )


@contextmanager
def seller_session(seller_id: UUID) -> Iterator[Session]:
    with SessionLocal() as session, session.begin():
        enter_seller_scope(session, seller_id)
        yield session
