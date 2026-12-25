# Kita

**One accurate view of a Philippine online seller's money across every channel.** Kita shows
what Shopee, Lazada, TikTok Shop and a seller's own website paid out and why, what's still owed,
what tax was withheld under RR 16-2023 and whether the BIR Form 2307s match, how much cash is
coming in the next 13 weeks, and how much the seller could safely borrow, in a report they can
share with a lender.

**Live demo: [kita-ph-aa0.pages.dev](https://kita-ph-aa0.pages.dev)** (click *Try the demo*; the API
sleeps when idle, so the first load can take a minute).

<p align="center">
  <img src="docs/screenshot.png" alt="Kita on a desktop browser" width="72%">
  <img src="docs/screenshot-mobile.png" alt="Kita on a phone" width="22%">
</p>

> Portfolio project, built to run at ₱0. All demo data is synthetic, fee rates are illustrative,
> and nothing here is tax or credit advice.

<!-- screenshot: Overview waterfall for Lakbay Bags, November 2026 -->

## What it does

| Area | What the seller gets |
|---|---|
| **Overview** | a monthly waterfall from gross sales through vouchers, commission, fees, shipping, refunds and withholding to net; cash received and still owed by channel |
| **Ledger** | every money event, filterable, with an order drawer showing items, events and payouts |
| **Channels** | Shopee, Lazada and TikTok report imports in any column layout; live PayMongo, Xendit and Shopify syncs with sync health; an optional TikTok Shop connection that matches settlements with reports already imported; Xero journals and bank deposits |
| **Payouts** | each payout's breakdown and the bank or GCash deposit it matched |
| **Exceptions** | short payouts, missing or combined deposits, stuck COD remittances, returns with no refund, double-charged fees, unusual payouts, missing or mismatched 2307s, each explained in plain language; a weekly summary in pesos with the 2307s to chase, also sent by webhook every Monday |
| **Taxes** | RR 16-2023 withholding by platform and quarter vs the 2307s on file; upload a 2307 and Kita reads it |
| **Products** | one product's sales across all channels, with listing matches the seller confirms |
| **Copilot** | "Why was my Lazada payout lower than last week?" answered from the ledger, with citations |
| **Forecast & Share** | 13-week cash forecast, an illustrative borrowing capacity with every line shown, and a lender link (web, JSON API, PDF) with expiry, view log and revoke |

## The AI, and what keeps it honest

Every AI feature runs behind one small provider interface (`kita/ai/llm.py`) with adapters for
**Ollama** (local, free; development and evals), **Gemini's free tier** (synthetic demo data
only, because free-tier inputs may be used for training) and **Claude** (only with a key the
visitor pastes, never stored). A router (`kita/ai/router.py`) tries routes in order, retries an
invalid answer once, falls back on errors and rate limits, and logs metadata (never content) for
each call.

| Feature | How | Guardrail |
|---|---|---|
| Report column mapper | known layout → keyword/fuzzy rules → LLM, schema-validated | the model names columns; code does all arithmetic; every row must reconcile or it's rejected |
| 2307 extraction | PDF text layer first, page images for scans | TIN format, single-quarter period and the 1% relationship checked in code; low-confidence fields flagged for review |
| Product matching | SKU rule → fastembed title similarity + price → LLM judge on close calls | the judge can only pick from given candidates; under 0.85 goes to review |
| Exception explainer | templates for everything (free), "Ask AI" on demand | may cite only ids present in its evidence |
| Copilot | a **hand-written agent loop** over schema-validated steps, so it works on any provider | read-only tools (changes only as proposals, below); every ₱ amount in an answer must appear in a tool result, else one retry and a visible warning |
| Approval-gated proposals | the copilot's `propose_action` drafts one of four allow-listed changes (resolve or ignore an exception, decide a product match, create a lender link, re-run reconciliation); the seller approves or rejects it | the model never writes: code runs the change after a click, through the same functions as the app's buttons; ids must come from a tool result in the same answer; the summary the seller approves is written by code, not the model; 3 per answer, 24 h expiry, stale state fails cleanly |
| Safe text-to-SQL | the copilot's `query_ledger` tool | sqlglot allows one SELECT over `copilot.*` views only; runs as a read-only role inside the seller's RLS scope with a 5 s timeout and 200-row cap; 30 attack queries in the tests |
| Hybrid RAG + rerank | Postgres full-text + pgvector (fastembed), reciprocal rank fusion, cross-encoder rerank | falls back to full-text if a model can't load; answers cite guide sections |
| Payout anomaly detection | classic statistics: robust z-score of each payout's take rate | the LLM explains flags, it doesn't produce them |
| MCP server | `python -m kita.mcp_server` exposes the same read-only tools to Claude Desktop or any MCP client | per-seller token, RLS applies |
| Feedback loop | thumbs-down answers and seller corrections (mappings, 2307s, matches) become `eval_candidates` | the owner reviews them before they join an eval set |

**Why no agent framework?** LangChain and LlamaIndex were deliberate choices, not omissions.
LlamaIndex does one job here, chunking the RAG corpus at ingest, where its Markdown parser saves
real work. The agent loop is about 150 lines that are easy to read, test with a scripted fake
provider, and keep provider-neutral; a framework would hide exactly the parts (validation, the
amount check, citations) that make it trustworthy.

### Evals

Every feature has an eval built on the demo generator's ground truth (`evals/`), runnable on
any route. Scores land in [`evals/results/score-table.md`](evals/results/score-table.md), one row
per model, so model choices are measured rather than assumed. See [evals/README.md](evals/README.md).

## Architecture

```
React SPA (Cloudflare Pages) ──/api/*──▶ Pages Function proxy ──▶ FastAPI (Render free, sleeps when idle)
                                                                       │  job queue (Postgres SKIP LOCKED)
                                                       Supabase Postgres 17: schema `kita` (forced RLS per seller),
                                                       schema `copilot` (read-only views), pgvector
GitHub Actions: CI · deploy (migrations, RAG ingest, Render deploy hook) · nightly demo reset + forecasts · sync tick
```

- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2, Alembic, psycopg 3. Money is integer centavos
  everywhere; business dates are Manila dates.
- **Frontend**: React, TypeScript, Vite, Tailwind, TanStack Query, Recharts.
- **Tenancy**: every seller table has forced row-level security; app requests run as a NOLOGIN
  role with the seller id set per transaction. Supabase's Data API never sees Kita's schemas.
- **Demo data**: `kita/demo/` generates a year of Lakbay Bags deterministically from a seed, with
  planted problems (a ₱1,204.00 short payout, a double shipping fee, a stuck COD remittance, a
  return with no refund, two payouts in one deposit, a missing and a wrong 2307), plus the
  platform reports and certificates a seller would actually have.

## Run locally

Needs Docker, uv and Node 22 (and optionally Ollama).

```bash
make db-up migrate seed   # Postgres 17 + pgvector on :5433, migrations, demo seller
make dev-api              # FastAPI on :8000
make dev-web              # Vite on :5173 (proxies /api)
make test                 # backend tests against Postgres, frontend tests
cd frontend && npx playwright install chromium && npm run test:e2e   # the demo in a browser, with axe checks
cd backend && uv run --group ingest python -m kita.rag.ingest   # build the RAG corpus
ollama pull qwen3:8b      # optional: a local model for the AI features and evals
```

No Docker? `scripts/pg.sh init` runs Postgres 17 + pgvector from Postgres.app on port 5435
(data in an APFS sparse image on an external disk; set `KITA_PGDATA` to put it anywhere), then
`export KITA_DATABASE_URL=postgresql+psycopg://kita:kita@localhost:5435/kita` and run the same
`make migrate seed test`. For Vite, `KITA_API_URL` points the `/api` proxy at another API port.

Deployment: [docs/deploy.md](docs/deploy.md). Automation example: [integrations/n8n](integrations/n8n).

## Status

Plans 1–10 of the [design](docs/superpowers/specs/2026-11-29-kita-design.md) are built
([plans](docs/superpowers/plans/)). The backend and frontend test suites, ruff, mypy and the
TypeScript check pass locally against Postgres 17 + pgvector, and every page has been checked in
a browser on the seeded demo. Not yet verified: the copilot and "Ask AI" against a real model
(no local model was installed for the check), and the live connectors (PayMongo, Xendit,
Shopify, Xero) against their test APIs. The TikTok Shop connector is newer: it is written from
TikTok's public documentation, its tests use a fake TikTok, and it stays hidden until an app is
configured ([setup and open questions](docs/marketplace-apis.md#tiktok-shop-connector)). See the [engineering log](docs/engineering-log.md).
