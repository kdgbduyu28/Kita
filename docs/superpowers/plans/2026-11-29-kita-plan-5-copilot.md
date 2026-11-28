# Kita Plan 5: Copilot, hybrid RAG with reranking, safe text-to-SQL, MCP server, feedback loop

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

**Goal:** A seller asks "Why was my Lazada payout on Nov 14 lower than the week before?" and gets
an answer whose every peso amount comes from a tool result, with clickable citations to payouts,
orders and rule passages. The same read-only tools are available to any MCP client. Thumbs-down
answers and seller corrections become eval candidates.

**Architecture:**
- `kita/rag/`: a corpus of Markdown guides written for Kita (`docs/corpus/`), chunked at ingest by
  LlamaIndex's `MarkdownNodeParser` (an optional `ingest` dependency group, so the runtime image
  stays small), stored in `kita.rag_chunks` with a `tsvector` and a `vector(384)` from fastembed's
  `BAAI/bge-small-en-v1.5`. Retrieval = full-text top 30 + vector top 30 → reciprocal rank fusion
  (k = 60) → cross-encoder rerank (`Xenova/ms-marco-MiniLM-L-6-v2`) → top 5. If the embedding or
  rerank model can't load, retrieval degrades to full-text and says so in its result.
- `kita/copilot/`: a hand-written agent loop over the provider-neutral `complete_json`: each step
  returns an `AgentStep` (a tool call or a final answer) validated against a schema, so it works on
  Ollama, Gemini and Claude alike. Max 6 tool calls per question.
- Safe text-to-SQL: `query_ledger(sql)` runs as `kita_readonly` inside the seller's RLS scope,
  against `copilot.*` views only (security-invoker views without file contents), parsed by
  `sqlglot` to exactly one `SELECT` with no functions on a deny list, `statement_timeout = 5s`,
  200-row cap.
- Answer check: every `₱` amount in the final answer must appear in some tool result; otherwise
  one retry with the offending amounts named, then the answer is shown with a warning.
- `kita/mcp_server.py`: FastMCP over stdio, authenticated by a per-seller token
  (`kita.mcp_tokens`, hash only), exposing the same read-only tools.
- `copilot_messages` stores questions, answers, steps and feedback; `eval_candidates` collects
  thumbs-down answers, mapping corrections and 2307 corrections for the owner to review.

**Constraints:** read-only tools only; nothing the copilot does writes ledger data. Demo:
copilot routes may include Gemini (synthetic data); per-user limit 20 questions a day, demo-wide
limit 300 a day; cached answers in `kita/demo/fixtures/copilot_answers.json` are served for the
suggested questions without a model call. Bring-your-own Claude key from the browser's
`sessionStorage` only, sent per request as `X-Claude-Key`.

## Tasks
1. Migration 0007: `rag_documents`, `rag_chunks` (global, readable by app roles),
   `copilot` schema with security-invoker views (`orders`, `order_lines`, `listings`, `channels`,
   `money_events`, `payouts`, `bank_transactions`, `exceptions`, `tax_withholding`),
   `kita_readonly` grants limited to those views' columns, `copilot_messages`, `eval_candidates`,
   `mcp_tokens` (seller RLS).
2. Corpus (`docs/corpus/*.md`, our own words) and `python -m kita.rag.ingest`.
3. `kita/rag/search.py`: `search(db, query, k=5) -> list[Passage]` with the fusion and rerank.
4. `kita/copilot/sql_guard.py`: `check_sql(sql) -> str` (normalized, LIMIT enforced) raising
   `UnsafeSQL`; `run_readonly(db, sql) -> ToolResult`.
5. `kita/copilot/tools.py`: `query_ledger`, `payout_breakdown(ref)`, `open_exceptions()`,
   `month_summary(month)`, `withholding_status()`, `search_rules(query)`; each returns
   `ToolResult(text, refs)`.
6. `kita/copilot/agent.py`: `answer(db, seller_id, question, routes) -> CopilotAnswer` with the
   loop, the amount check and citations; `kita/api/copilot.py`: `POST /copilot/ask`,
   `POST /copilot/messages/{id}/feedback`, `GET /copilot/suggestions`, `POST /mcp/tokens`.
7. MCP server, feedback → `eval_candidates` hooks in imports and taxes confirm routes.
8. Frontend `pages/Copilot.tsx` (chat, suggestions, citations, thumbs, BYO key, MCP token).
9. Evals: `evals/rag/run.py` (recall@5 on 24 questions with gold chunks),
   `evals/copilot/run.py` (questions with answers computed from the ground truth by SQL; grade =
   the expected amount appears and no unsupported amounts). Guard tests in pytest cover 30
   adversarial SQL strings.
