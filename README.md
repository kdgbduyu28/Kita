# Kita

**One accurate view of a Philippine online seller's money across every channel.** Kita shows
what Shopee, Lazada, TikTok Shop and a seller's own website paid out and why, what's still
owed, what tax was withheld under RR 16-2023, and, later, how much the seller could safely borrow,
in a report they can share with a lender.

> Portfolio project. All demo data is synthetic, fee rates are illustrative, and nothing here is
> tax advice.

<!-- screenshot: Overview waterfall for Lakbay Bags, November 2026 -->

## What works today (Plan 1)

- **Try the demo** signs you in as *Lakbay Bags*, a made-up shop with a year of orders.
- **Overview**: a monthly waterfall from gross sales through vouchers, commission, fees,
  shipping, refunds and withholding tax down to net, plus cash received and still owed by channel.
- **Ledger**: every money event, filterable, with an order drawer showing items, events and payouts.
- Every seller's data is isolated by **Postgres row-level security**, tested for every route.

## Architecture

```
React SPA (Cloudflare Pages) ──/api/*──▶ Pages Function proxy ──▶ FastAPI (Azure Container Apps)
                                                                       │
                                                       Supabase Postgres 17 (schema `kita`, RLS)
```

- **Backend**: Python 3.12, FastAPI, SQLAlchemy 2, Alembic, psycopg 3. Money is integer centavos.
- **Frontend**: React, TypeScript, Vite, Tailwind, TanStack Query, Recharts.
- **Demo data**: `kita/demo/` generates the ledger deterministically from a seed, with planted
  anomalies (a short payout, a double-charged shipping fee, a stuck COD remittance, a return
  with no refund, two payouts deposited as one). Later plans' evals use the same ground truth.

## Run locally

Needs Docker, uv and Node 22.

```bash
make db-up migrate seed   # Postgres 17 + pgvector on :5433, migrations, demo seller
make dev-api              # FastAPI on :8000
make dev-web              # Vite on :5173 (proxies /api)
make test                 # backend tests against Postgres, frontend tests
```

Deployment: see [docs/deploy.md](docs/deploy.md).

## Roadmap

Design: [docs/superpowers/specs/2026-11-29-kita-design.md](docs/superpowers/specs/2026-11-29-kita-design.md).

1. ✅ Foundation: schema, RLS, auth, demo generator, Overview and Ledger
2. Report imports with an AI column mapper; the provider layer (Ollama, Gemini, Claude), model router, eval harness and per-model score table
3. Reconciliation, payout anomaly detection and the exceptions queue
4. Live connectors: PayMongo, Xendit, Shopify dev store
5. Withholding tracker and 2307 / bank statement extraction
6. Copilot with hybrid RAG + reranking, safe text-to-SQL, an MCP server and a feedback loop
7. Product matching across channels
8. Cash forecast, borrowing capacity and the lender share link + API; BigQuery export
9. Xero connector
10. Polish: score table, demo video, write-up
