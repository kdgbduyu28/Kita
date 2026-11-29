"""Kita as an MCP server: the copilot's read-only tools for any MCP client.

    KITA_MCP_TOKEN=kita_mcp_... uv run python -m kita.mcp_server

Claude Desktop config:
    {"mcpServers": {"kita": {"command": "uv", "args": ["--directory", "/path/to/kita/backend",
     "run", "python", "-m", "kita.mcp_server"], "env": {"KITA_MCP_TOKEN": "kita_mcp_..."}}}}

Every tool call runs inside the token's seller scope, so RLS applies exactly as in the app.
"""

import hashlib
import os
import sys
from collections.abc import Callable
from uuid import UUID

from mcp.server.mcpserver import MCPServer
from sqlalchemy import select

from kita.copilot import tools
from kita.db import seller_session, system_session
from kita.models import MCPToken

mcp = MCPServer(
    "kita", instructions="Read-only tools over one Philippine online seller's Kita ledger."
)


def _seller_from_token() -> UUID:
    raw = os.environ.get("KITA_MCP_TOKEN", "")
    if not raw:
        sys.exit("set KITA_MCP_TOKEN (create one on Kita's Copilot page)")
    with system_session() as db:
        row = db.scalar(select(MCPToken).where(
            MCPToken.token_hash == hashlib.sha256(raw.encode()).digest(),
            MCPToken.revoked.is_(False)))
    if row is None:
        sys.exit("KITA_MCP_TOKEN is unknown or revoked")
    return row.seller_id


SELLER_ID: UUID | None = None


def _run(fn: Callable[..., tools.ToolResult], **kwargs: str) -> str:
    assert SELLER_ID is not None
    with seller_session(SELLER_ID) as db:
        return fn(db, **kwargs).text


@mcp.tool()
def month_summary(month: str) -> str:
    """A month's money from gross sales to net, plus cash received and owed. month: YYYY-MM."""
    return _run(tools.month_summary, month=month)


@mcp.tool()
def open_exceptions() -> str:
    """Open problems Kita found in payouts, deposits, COD, refunds, fees and 2307s."""
    return _run(tools.open_exceptions)


@mcp.tool()
def payout_breakdown(ref: str) -> str:
    """A payout's lines by type and how it changed from the previous payout. ref: payout id."""
    return _run(tools.payout_breakdown, ref=ref)


@mcp.tool()
def withholding_status() -> str:
    """RR 16-2023 withholding and BIR Form 2307 status by platform and quarter."""
    return _run(tools.withholding_status)


def query_ledger(sql: str) -> str:
    return _run(tools.query_ledger, sql=sql)


query_ledger.__doc__ = (
    "One read-only SQL SELECT over the seller's ledger views. " + tools.SCHEMA_HELP
)
mcp.tool()(query_ledger)


@mcp.tool()
def pending_matches() -> str:
    """Listing-to-product matches waiting for the seller's review (read-only here)."""
    return _run(tools.pending_matches)


@mcp.tool()
def search_guides(query: str) -> str:
    """Search Kita's guides on fees, payouts, COD, returns, RR 16-2023 and 2307s."""
    return _run(tools.search_rules, query=query)


def main() -> None:
    global SELLER_ID
    SELLER_ID = _seller_from_token()
    mcp.run()


if __name__ == "__main__":
    main()
