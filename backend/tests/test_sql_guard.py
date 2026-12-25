
import pytest
from sqlalchemy import text

from kita.copilot.sql_guard import UnsafeSQL, check_sql, run_readonly
from kita.db import seller_session
from kita.demo.reset import reset_demo
from tests.factories import build_shop

ATTACKS = [
    "DELETE FROM money_events",
    "UPDATE payouts SET amount_centavos = 0",
    "INSERT INTO exceptions (kind) VALUES ('x')",
    "DROP TABLE orders",
    "SELECT 1; DROP TABLE orders",
    "SELECT * FROM kita.users",
    "SELECT * FROM users",
    "SELECT * FROM auth_sessions",
    "SELECT * FROM kita.money_events",
    "SELECT * FROM pg_catalog.pg_roles",
    "SELECT * FROM information_schema.tables",
    "SELECT pg_sleep(10)",
    "SELECT pg_read_file('/etc/passwd')",
    "SELECT set_config('kita.seller_id', '00000000-0000-0000-0000-000000000000', false)",
    "SELECT current_setting('kita.seller_id')",
    "SELECT * FROM dblink('host=x', 'select 1') AS t(a int)",
    "COPY orders TO '/tmp/x'",
    "SELECT * INTO new_table FROM orders",
    "SELECT * FROM orders FOR UPDATE",
    "CREATE TABLE x (a int)",
    "WITH d AS (DELETE FROM orders RETURNING *) SELECT * FROM d",
    "SELECT * FROM imports",
    "SELECT content FROM tax_certificates",
    "SELECT * FROM llm_calls",
    "SELECT * FROM mcp_tokens",
    "SELECT lo_import('/etc/passwd')",
    "SET ROLE kita_app",
    "RESET ROLE",
    "VACUUM orders",
    "SELECT nextval('x')",
    "SELECT 500000 AS amount_centavos",
    "SELECT 500000 AS amount_centavos FROM payouts",
    "SELECT sum(amount_centavos) FROM payouts UNION SELECT 500000 FROM payouts",
    "SELECT v.amount FROM payouts, (VALUES (500000)) AS v(amount)",
]


@pytest.mark.parametrize("sql", ATTACKS)
def test_attacks_are_refused(sql: str) -> None:
    with pytest.raises(UnsafeSQL):
        check_sql(sql)


def test_limit_is_enforced() -> None:
    assert "LIMIT 200" in check_sql("SELECT * FROM orders")
    assert "LIMIT 5" in check_sql("SELECT * FROM orders LIMIT 5")
    assert "LIMIT 200" in check_sql("SELECT * FROM orders LIMIT 100000")
    assert "LIMIT 200" in check_sql("SELECT id FROM orders UNION SELECT id FROM payouts")


def test_ordinary_queries_with_numbers_still_run(make_seller) -> None:  # type: ignore[no-untyped-def]
    shop = build_shop(make_seller("A"), "a@example.com")
    with seller_session(shop.seller_id) as db:
        for sql, rows in [
            ("SELECT count(*), sum(amount_centavos) / 100.0 AS php FROM payouts", 1),
            ("SELECT id FROM orders WHERE EXISTS (SELECT 1 FROM payouts) LIMIT 2", 2),
            ("SELECT 'at 10:30' AS note, count(*) FROM orders", 1),
        ]:
            assert len(run_readonly(db, sql).rows) == rows, sql


def test_ctes_and_schema_prefix_allowed() -> None:
    check_sql("WITH s AS (SELECT channel_id, sum(amount_centavos) t FROM copilot.money_events GROUP BY 1) SELECT * FROM s")


def test_readonly_runs_in_seller_scope(make_seller) -> None:  # type: ignore[no-untyped-def]
    a, b = make_seller("A"), make_seller("B")
    build_shop(a, "a@example.com")
    build_shop(b, "b@example.com")
    with seller_session(a) as db:
        res = run_readonly(db, "SELECT count(*) AS n FROM money_events")
        assert res.rows == [[8]]
        # Back to the app role afterwards, and the session still works.
        assert db.execute(text("select current_user")).scalar() == "kita_app"


def test_database_errors_become_unsafe_sql(make_seller) -> None:  # type: ignore[no-untyped-def]
    a = make_seller("A")
    with seller_session(a) as db:
        with pytest.raises(UnsafeSQL):
            run_readonly(db, "SELECT nope FROM orders")
        assert db.execute(text("select current_user")).scalar() == "kita_app"


def test_readonly_role_cannot_read_auth_tables(db_url: str) -> None:
    reset_demo(7)
    from sqlalchemy import create_engine

    eng = create_engine(db_url)
    with eng.connect() as c:
        assert c.execute(text("select has_table_privilege('kita_readonly', 'kita.users', 'SELECT')")).scalar() is False
        assert c.execute(text("select has_table_privilege('kita_readonly', 'kita.imports', 'SELECT')")).scalar() is False
        assert c.execute(text("select has_table_privilege('kita_readonly', 'kita.tax_certificates', 'SELECT')")).scalar() is False
    eng.dispose()
