"""Tests run against a real Postgres (docker compose `db`, or CI's service).

A fresh database `<name>_test` is created once per run and migrated; every test starts with
empty seller data.
"""

import os
from collections.abc import Callable, Iterator
from uuid import UUID

import pytest
from sqlalchemy import create_engine, make_url, text

BASE_URL = os.environ.get(
    "KITA_DATABASE_URL", "postgresql+psycopg://kita:kita@localhost:5433/kita"
)
_base = make_url(BASE_URL)
TEST_URL = _base.set(database=f"{_base.database}_test").render_as_string(hide_password=False)
os.environ["KITA_DATABASE_URL"] = TEST_URL
os.environ.setdefault("KITA_COOKIE_SECURE", "false")

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402


@pytest.fixture(scope="session")
def db_url() -> str:
    admin = create_engine(BASE_URL, isolation_level="AUTOCOMMIT")
    test_db = make_url(TEST_URL).database
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{test_db}" WITH (FORCE)'))
        conn.execute(text(f'CREATE DATABASE "{test_db}"'))
    admin.dispose()
    # Supabase has these roles; create them so the "not exposed" test means something.
    tmp = create_engine(TEST_URL, isolation_level="AUTOCOMMIT")
    with tmp.connect() as conn:
        for role in ("anon", "authenticated"):
            conn.execute(
                text(
                    f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname='{role}') "
                    f"THEN CREATE ROLE {role} NOLOGIN; END IF; END $$"
                )
            )
    tmp.dispose()
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", TEST_URL)
    command.upgrade(cfg, "head")
    return TEST_URL


@pytest.fixture(autouse=True)
def _clean(request: pytest.FixtureRequest) -> Iterator[None]:
    yield
    if "db_url" in request.fixturenames:
        from kita.db import engine

        with engine.begin() as conn:
            conn.execute(text("TRUNCATE kita.sellers, kita.rate_limit_hits CASCADE"))


@pytest.fixture
def make_seller(db_url: str) -> Callable[[str], UUID]:
    from kita.db import system_session
    from kita.models import Seller

    def make(name: str) -> UUID:
        with system_session() as db:
            seller = Seller(slug=name.lower().replace(" ", "-"), name=name)
            db.add(seller)
            db.flush()
            return seller.id

    return make


@pytest.fixture
def client(db_url: str):  # type: ignore[no-untyped-def]
    from fastapi.testclient import TestClient

    from kita.api.app import create_app

    return TestClient(create_app())


@pytest.fixture(scope="session")
def demo_truth():  # type: ignore[no-untyped-def]
    """The demo generator's ground truth (seed 7), shared by demo, import and recon tests."""
    from kita.demo.generate import generate

    return generate(7)
