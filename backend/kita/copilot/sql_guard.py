"""Safe text-to-SQL for the copilot.

Layers, each enough on its own to stop most mistakes:
1. sqlglot parse: exactly one SELECT, only `copilot.*` views, no dangerous functions;
2. a LIMIT is enforced;
3. it runs as the read-only role `kita_readonly`, whose search path is the `copilot` schema of
   security-invoker views, inside the seller's RLS scope, with a 5 s statement timeout.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any

import sqlglot
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlglot import exp

from kita.ai.amounts import amounts_in

ALLOWED_VIEWS = {
    "channels", "listings", "orders", "order_lines", "money_events", "payouts",
    "bank_transactions", "exceptions", "tax_withholding",
}
DENIED_FUNCTIONS = {
    "pg_sleep", "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "lo_import", "lo_export",
    "dblink", "set_config", "current_setting", "pg_terminate_backend", "pg_cancel_backend",
    "query_to_xml", "txid_current", "pg_advisory_lock", "nextval", "setval",
}
MAX_ROWS = 200
TIMEOUT_MS = 5000


class UnsafeSQL(ValueError):
    pass


def _refuse_typed_in_numbers(tree: exp.Expression) -> None:
    """`SELECT 500000 AS amount` would make a number the model invented look like a result."""
    for select in tree.find_all(exp.Select):
        if select.find_ancestor(exp.Exists):  # EXISTS (SELECT 1 ...) returns no value
            continue
        for column in select.expressions:
            if column.find(exp.Column, exp.Star):
                continue
            if any(not literal.is_string or amounts_in(literal.name)
                   for literal in column.find_all(exp.Literal)):
                raise UnsafeSQL("select columns of the views, not typed-in numbers")


def check_sql(sql: str) -> str:
    """Return a normalized, LIMITed query, or raise UnsafeSQL saying why."""
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except sqlglot.errors.ParseError as exc:
        raise UnsafeSQL(f"couldn't parse the query: {exc}") from exc
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        raise UnsafeSQL("send exactly one statement")
    tree = statements[0]
    if not isinstance(tree, exp.Select | exp.Union | exp.Intersect | exp.Except):
        raise UnsafeSQL("only SELECT queries are allowed")
    for node in tree.walk():
        if isinstance(node, exp.Insert | exp.Update | exp.Delete | exp.Drop | exp.Create
                      | exp.Alter | exp.Command | exp.Into | exp.Lock):
            raise UnsafeSQL("only read-only SELECT queries are allowed")
        if isinstance(node, exp.Values):
            raise UnsafeSQL("read values from the views instead of typing them in")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    reads_a_view = False
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        schema = (table.db or "").lower()
        if name in ctes and not schema:
            continue
        if schema not in ("", "copilot") or name not in ALLOWED_VIEWS:
            raise UnsafeSQL(f"table {table.sql()} isn't available; use: {sorted(ALLOWED_VIEWS)}")
        reads_a_view = True
    if not reads_a_view:
        raise UnsafeSQL(f"read from at least one of the views: {sorted(ALLOWED_VIEWS)}")
    _refuse_typed_in_numbers(tree)
    for fn in tree.find_all(exp.Func):
        name = (fn.sql_name() if not isinstance(fn, exp.Anonymous) else fn.name).lower()
        if name in DENIED_FUNCTIONS or name.startswith("pg_"):
            raise UnsafeSQL(f"function {name} isn't allowed")
    if isinstance(tree, exp.Select):
        limit = tree.args.get("limit")
        current = None
        if limit is not None:
            try:
                current = int(limit.expression.this)
            except (AttributeError, TypeError, ValueError):
                current = None
        if current is None or current > MAX_ROWS:
            tree = tree.limit(MAX_ROWS)
    else:
        tree = exp.select("*").from_(tree.subquery("q")).limit(MAX_ROWS)
    return tree.sql(dialect="postgres")


@dataclass(frozen=True)
class QueryResult:
    columns: list[str]
    rows: list[list[Any]]
    truncated: bool


def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v) if v % 1 else int(v)
    if isinstance(v, date):
        return v.isoformat()
    return v if isinstance(v, int | float | str | bool) or v is None else str(v)


def run_readonly(db: Session, sql: str) -> QueryResult:
    """Run a checked query as kita_readonly inside a savepoint, then return to kita_app.

    On an error the savepoint rolls back, which also undoes the SET LOCALs.
    """
    safe = check_sql(sql)
    with db.begin_nested():
        db.execute(text("SET LOCAL ROLE kita_readonly"))
        db.execute(text(f"SET LOCAL statement_timeout = {TIMEOUT_MS}"))
        db.execute(text("SET LOCAL search_path = copilot"))
        try:
            # A colon inside a string ('10:30') isn't a parameter.
            result = db.execute(text(safe.replace(":", "\\:")))
            columns = list(result.keys())
            rows = [[_plain(v) for v in r] for r in result.fetchmany(MAX_ROWS + 1)]
        except DBAPIError as exc:
            raise UnsafeSQL(f"the database rejected the query: {exc.orig}") from exc
        db.execute(text("SET LOCAL ROLE kita_app"))
        db.execute(text("SET LOCAL search_path = kita, public"))
        db.execute(text("SET LOCAL statement_timeout = 0"))
    return QueryResult(columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS)
