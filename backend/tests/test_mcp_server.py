import asyncio


def test_mcp_server_imports_and_lists_read_only_tools() -> None:
    from kita import mcp_server

    tools = asyncio.run(mcp_server.mcp.list_tools())
    names = {t.name for t in tools}
    assert {"month_summary", "open_exceptions", "payout_breakdown", "withholding_status",
            "query_ledger", "pending_matches", "search_guides"} <= names
    # Proposals stay in the app, where a person approves them.
    assert "propose_action" not in names
