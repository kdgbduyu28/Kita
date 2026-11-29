# Kita: design

*2026-11-29. Status: approved by the owner ("go with best"); Plans 1–10 coded, unverified.*

Kita ("income", also "to see") is a web app that gives a Philippine online seller one accurate
view of their money across every channel they sell on. It shows what each channel paid out
and why, what is still owed, what tax was withheld, and how much the seller could safely
borrow. The seller can share a read-only report of all this with a lender.

---

## 1. Why it exists

### 1.1 The owner's goal

Kita is a portfolio project with a **₱0 running budget**. It is aimed at three job listings
(the owner's estimate of fit in brackets):

| Listing | What it asks for | Where Kita shows it |
|---|---|---|
| **Emapta** (~90%; their client lends to online sellers based on sales data) | Python, SQL, e-commerce and accounting integrations, reconciliation, cash forecasting, lender reporting, using AI coding tools responsibly | the connectors and sync framework, the reconciliation ledger, the forecast and borrowing capacity, the lender report API, the engineering log |
| **GenAI engineer** (BGC, ~85%) | LLM features in production: structured outputs, document extraction, RAG, agents and tool calling, a vector database, evals, privacy and responsible AI; prefers Azure (AI Foundry / AI Services), LangChain / LlamaIndex / Semantic Kernel, Docker | the report column mapper, 2307 and statement extraction, product matching, the copilot agent, hybrid RAG with reranking, an MCP server, model routing, an eval suite with a per-model score table |
| **Automotive SaaS** (~40%) | 5+ years of C#/.NET at its core; LLMs, RAG, agents and AI coding tools as nice-to-haves | covers the nice-to-haves only. Kita is **not** designed around this role, because the C# requirement can't be met by a project |

It also fills a gap in the portfolio. None of the owner's projects has LLM features,
syncing with third-party commerce or accounting APIs, or tested financial forecasting.

### 1.2 The problem in the Philippines

A typical PH online seller sells on **Shopee + Lazada + TikTok Shop + their own site**, and
gets paid through marketplace wallets, **PayMongo**, **Xendit** or **GCash**. Each platform
sees only its own slice. Shopee and Lazada lend to their sellers using their own data, but no
one sees the whole business. A bank or independent lender sees none of it, so the seller's
"I make ₱500k a month" can't be checked.

The money is hard to follow because of PH-specific flows:

- marketplace commission, transaction fees, and shipping-fee subsidies or charges
- vouchers, split by who paid for them (the seller or the platform)
- **COD**: remittance delays, failed deliveries and returned parcels
- **RR 16-2023** (in force since 2024): marketplaces withhold **1% on one-half of the gross
  remittance** (an effective 0.5%). The seller needs a **BIR Form 2307** from each platform to
  credit it against their income tax. Certificates go missing all the time.

Kita turns all of that into one ledger that reconciles from order to cash.

### 1.3 Why not just use ChatGPT

General chatbots already cover public Q&A. What they lack is the seller's private data and
permissions, and they can't work in volume without someone typing. They also can't reconcile thousands of rows reliably,
don't do money math deterministically, and can't produce a report a lender can trust. Kita's
AI works *on the seller's own records*. Every number comes from tested code, and every AI
output is checked, cited or sent for review.

---

## 2. Goals, non-goals, anti-goals

### Goals

1. A public demo that tells the whole story in about two minutes: **connect or import
   channels → see the reconciled ledger → resolve exceptions → ask the copilot → check the 2307s
   → see the forecast and borrowing capacity → share with a lender.**
2. Real integrations where free test modes exist (PayMongo, Xendit, a Shopify dev store,
   a Xero demo company), built to production patterns: incremental sync, idempotency,
   retries, rate limits, failed-sync monitoring.
3. Marketplace data (Shopee, Lazada, TikTok Shop) through the seller-center report files
   that every PH seller already downloads, with an AI mapper that copes with changing layouts.
4. The AI features in §7, each with an eval, and a **score table per model** (accuracy,
   faithfulness, permission leaks, latency, cost per 1,000 calls at list price) showing which model
   is good enough for each task.
5. Money math, forecasting and borrowing capacity as tested Python code.
6. One app: the seller is the only user who signs up. The lender gets a share link and an API.
7. ₱0 to run: free tiers and local models only (§9.3).

### Non-goals

- Lending money, credit decisions on real people, or connecting to real banks.
- Real seller or customer data. All demo data is synthetic, plus platform test modes.
- Byppo, its code, its schema or its name (it's a client's private system). In interviews the
  owner tells it as: "At Byppo I built the payout side for 219 merchants via Stripe Connect;
  Kita checks payouts from the seller's side." A real pilot with Byppo merchants would need the
  client's OK first.
- Multi-agent orchestration: nothing in Kita needs it, and forcing it in looks like a gimmick.
- Fine-tuning: no posting asks for it (possible later with MLX LoRA on the column mapper).
- Filing taxes or giving tax advice. Kita tracks and flags; it carries a "not tax advice" notice.
- Live Shopee, Lazada or TikTok API access (needs partner approval). Connectors against their
  docs, using recorded fixtures, are a stretch goal (§12).
- A native mobile app. The web app is responsive.
- Payments: Kita reads money data and never moves money.

### Anti-goals (failure even if it works)

- **"Sukat with Shopify data."** If the AI features and integrations feel bolted on, Kita
  has failed its purpose. They are the centre of the product, not an add-on.
- **An LLM doing arithmetic.** Every peso in the UI or a report comes from SQL or Python.
  The model explains, maps, extracts and matches. It never computes a total that is shown as fact.
- **A demo that costs money.** Nothing in Kita may create a bill (§9.3).
- **Real data on a free hosted LLM tier.** Free tiers may use inputs to improve their
  products, so only synthetic sample documents ever go to one. Real-file uploads are off
  in the public demo.
- **Customer PII sent to the model.** Buyer names, phone numbers and addresses never leave the
  database in a prompt (§9.1).

---

## 3. Approaches considered

### 3.1 Product shape

| | Description | Trade-off |
|---|---|---|
| **A. Seller app with a lender share link** (**picked**) | the seller uses Kita; a consented, read-only report goes to a lender by link or API | covers both listings; one app, one login, one demo |
| B. Lender console | an underwriter reviews many sellers' cash flow | closest to Emapta's daily work, but little room for the copilot and document AI the GenAI role wants |
| C. Two separate apps | seller app plus lender portal | twice the UI and auth for no extra story |

The owner picked A and asked for a single app: the lender side is a share link plus an API
endpoint, not a second app.

### 3.2 Marketplace data

| | Trade-off |
|---|---|
| **Report-file import with an AI column mapper** (**picked**) | works today with no partner approval; this is how sellers actually work; the mapper is a strong, measurable AI feature |
| Partner APIs | needs approval and a real seller account; Lazada and TikTok sandboxes unconfirmed |
| Scraping seller centers | breaks terms of service; out |

### 3.3 Backend stack

| | Trade-off |
|---|---|
| **FastAPI + SQLAlchemy 2 + Alembic + Postgres** (**owner's call is Python + Postgres; FastAPI is my call**) | light and fast for a mostly-API service; typed Pydantic models double as the structured-output schemas; common in GenAI listings; clearly different from Sukat's Django |
| Django + DRF | the owner already shows this in Sukat; heavier for a mostly-API service |

### 3.4 LLM providers and the copilot's agent loop

The owner set a ₱0 budget, so no single paid provider can run everything:

| Use | Provider (owner's decision) |
|---|---|
| Development and every eval run | **Ollama** on the owner's Mac (e.g. Qwen3 for text and tool calling, Qwen2.5-VL for scans; weights on the external SSD) |
| The public demo | **replays stored results**: extractions, matches, explanations and copilot answers for the demo seller are computed once with their traces and saved. Browsing calls no model |
| "Try it live" in the demo | **Gemini's free API tier**, on sample documents only; a friendly "demo limit reached" message when its rate limit hits |
| Bring your own key | a visitor can paste their own **Claude** key; it is used per request and never stored. Claude calls use `claude-opus-5-5` with server-side refusal fallbacks |

So every AI feature calls one small `LLMProvider` interface with an adapter per provider
(Ollama, Gemini, Claude), and a **router** picks the model per task with a fallback
provider when one fails or rate-limits (§7). The copilot's agent loop is **hand-written over
that interface** (my call): an SDK-specific helper such as Anthropic's tool runner or Managed
Agents would tie the loop to one provider, and a hand-built loop is what the GenAI listing
wants to see anyway. The copilot module exposes one `answer(question, seller)` function.
GitHub Models was considered as an Azure-flavoured free tier and dropped: reports say it was
retired in July 2026, which couldn't be confirmed from GitHub itself.

### 3.5 RAG retrieval

| | Trade-off |
|---|---|
| **Hybrid: Postgres full-text + pgvector, embeddings from a local `fastembed` model, then a local cross-encoder reranker** (**owner's decision: hybrid + reranking**) | no extra vendor or bill; hybrid search handles exact terms like "RR 16-2023" and "2307"; reranking is what production RAG looks like |
| Hosted embeddings API | another vendor key and bill |
| Full-text only | weaker on paraphrased questions; less of a RAG showcase |

---

## 4. The product

### 4.1 Who uses it

- **Seller** (the only account type): a small or mid-size PH online seller. In the demo this
  is a synthetic shop, **"Lakbay Bags"**, selling bags and accessories on all four channels.
- **Lender** (no account): opens a share link, or calls the report API with the link's token.
- **Visitor**: taps "Try the demo" and gets the demo seller, read-only for writes that matter,
  reset nightly.

### 4.2 Screens

```
┌ Kita ─────────────────────────────────────────────── Lakbay Bags ▾ ┐
│ Overview │ Ledger │ Payouts │ Exceptions (7) │ Taxes │ Forecast │  │
│ Copilot  │ Channels │ Share                                         │
└────────────────────────────────────────────────────────────────────┘
```

1. **Overview**: this month's gross sales, net after fees, cash received, cash still owed by
   channel, open exceptions, 2307s missing. A waterfall chart: gross → vouchers → commission →
   fees → shipping → returns → withholding → net → received.
2. **Channels**: connect PayMongo, Xendit, Shopify (OAuth or test keys); upload Shopee,
   Lazada or TikTok report files; upload bank or GCash statements. Each channel shows its last
   sync, its status, and failed runs with the error and a retry button.
3. **Ledger**: every money event, filterable by channel, type, date and order; drill from an
   order into its events and the payout that settled it.
4. **Payouts**: each payout with its breakdown (which orders and fees make it up) and its
   match to a bank or GCash deposit. Unmatched or short payouts are flagged.
5. **Exceptions**: the review queue. Every gap the reconciliation finds (payout ≠ sum of its
   events, deposit missing, COD remittance overdue, a return with no refund event, an
   uncertain product match, a low-confidence extracted field), each with an AI-drafted
   explanation, its evidence, and actions: accept, fix, ignore with a reason.
6. **Taxes**: withholding by platform and quarter, the expected amount computed under
   RR 16-2023, 2307s uploaded and extracted, and a "missing or mismatched certificate" list.
7. **Forecast**: 13-week cash-in forecast by channel, with a range; borrowing capacity with
   its formula shown line by line.
8. **Copilot**: chat. "Why was my Lazada payout on Nov 14 ₱8,240 lower than the week
   before?" Answers cite ledger rows (clickable) and policy passages. Suggested questions for
   the demo.
9. **Share**: create a lender share link (pick the period and sections, set an expiry),
   see who viewed it and when, revoke it.

Lender side: `/r/{token}` shows a read-only report (verified monthly cash in, payout history
and reliability, returns rate, the forecast and borrowing capacity, the data sources and
their last sync), downloadable as PDF. `GET /api/v1/lender/reports/{token}` returns the same as JSON.

---

## 5. Architecture

```
            Cloudflare Pages (React SPA)                    lender browser / API client
                       │  same-origin /api/* via a Pages Function proxy │ token
                       ▼                                              ▼
            ┌──────────────── FastAPI (Azure Container Apps, scale to zero) ──────────────┐
            │ api/: auth, channels, ledger, recon, taxes, forecast, copilot, share, lender│
            │ ai/: mapper, extractor, matcher, explainer, copilot agent, rag              │
            │ domain/: ledger rules, reconciliation, withholding, forecast, capacity      │
            │ connectors/: paymongo, xendit, shopify, xero, file importers (shopee, …)    │
            └───────────────┬────────────────────────────────────────┬──────────────────┘
                            │ SQLAlchemy / psycopg 3                  │ jobs (SKIP LOCKED)
                            ▼                                         ▼
                     Supabase Postgres 17 (+pgvector)        worker loop (in the API process)
                     RLS per seller                          sync runs, imports, AI batches
                            ▲
           GitHub Actions cron ── nightly demo reset, scheduled syncs (calls a signed endpoint)
```

- **Monorepo** `kita/`: `backend/` (uv, Python 3.12), `frontend/` (Vite), `docs/`, `scripts/`,
  `evals/`, `backend/Dockerfile`, `docker-compose.yml` (Postgres 17 + pgvector for local dev, matching
  Supabase), a `Makefile`.
- **Jobs**: a `jobs` table polled with `SELECT … FOR UPDATE SKIP LOCKED`. No Redis. The
  worker loop runs inside the API process (one container app keeps it inside the free allowance),
  started from FastAPI's lifespan hook; the same code runs as `python -m kita.worker` so it can
  move to its own service later. A GitHub Actions cron calls a signed `/internal/tick`
  endpoint to wake the scaled-to-zero app for scheduled syncs.
- **Same origin**: the SPA calls `/api/*` on its own domain; a Cloudflare Pages Function
  forwards those requests to the Azure Container App. Cookies stay first-party (no third-party cookie blocking).
- **Schema `kita`, not `public`**: Supabase's Data API (PostgREST) exposes `public` to its
  `anon` and `authenticated` roles. All Kita tables live in schema `kita`, which isn't
  exposed, and `anon`/`authenticated` get no grants on it. A test asserts this.
- **Database connection**: Supabase's session pooler (IPv4, port 5432), because `SET LOCAL`
  and psycopg's prepared statements need session-level behaviour; `prepare_threshold=None`
  as a guard.
- **Tenancy**: every seller-owned table has `seller_id`. Postgres RLS policies use
  `current_setting('kita.seller_id')`, set per request and per job. The copilot's SQL tool runs
  as a separate read-only role under the same policies.
- **Money**: integer centavos (`bigint`), currency always `PHP`. No floats anywhere in money paths.
- **Time**: stored in UTC, shown in `Asia/Manila`. Settlement dates are dates, not timestamps.

---

## 6. Data model

### 6.1 Canonical ledger

| Table | Purpose |
|---|---|
| `sellers` | the tenant; TIN status and the withholding-exemption flag (sworn declaration filed or not) |
| `users` | login for a seller (email, password hash); one seller can have many users |
| `channels` | one row per connected source: `kind` (shopee, lazada, tiktok, shopify, paymongo, xendit, gcash, bank, xero), credentials (encrypted), sync cursor, status |
| `orders` | channel order: external id, placed/delivered/settled dates, status (incl. COD, returned, failed delivery), payment method, gross, and the platform-funded voucher amount (informational; it doesn't change the seller's money) |
| `order_lines` | line items → `listings` |
| `listings` | a product as one channel sells it (title, SKU, price) |
| `products` | Kita's canonical product; `listing_product_matches` links listings to it, with confidence and source (rule, AI, human) |
| `money_events` | the heart: one signed amount per event. `type` ∈ sale, seller_voucher, commission, transaction_fee, service_fee, shipping_fee_charged, shipping_subsidy, return_shipping, refund, withholding_tax, adjustment. Payouts are rows in `payouts`, never money events, so nothing is counted twice. Links to `order_id` and `payout_id` where known. Unique `(channel_id, external_key)` for idempotency |
| `payouts` | channel → seller-wallet or bank transfer: amount, date, reference |
| `bank_transactions` | from bank or GCash statement imports |
| `payout_deposit_matches` | payout ↔ bank transaction, with method and confidence |
| `exceptions` | review queue items: kind, severity, evidence (JSON of ids), AI explanation, status, resolution |
| `tax_certificates` | uploaded 2307s: platform, period, amounts withheld, the extracted fields with per-field confidence, the file |
| `rules` | versioned rules with citations (withholding rate, the half-of-gross base, thresholds, platform fee schedules) and `effective_from`/`effective_to` |

### 6.2 Integration and ops

`sync_runs` (channel, started, finished, status, counts, error, cursor before/after), `imports`
(uploaded file, detected layout, mapping used, row counts, rejected rows), `column_mappings`
(header fingerprint → mapping, confirmed by the user or not), `jobs`, `share_links` (token
hash, seller, scope, expiry, revoked), `share_views`, `llm_calls` (feature, model, input and
output tokens, cost, latency, prompt version, outcome; never the prompt text for seller data),
`documents` and `chunks` (RAG corpus with `tsvector` and `vector(384)`).

### 6.3 Core invariants (tested)

1. For every settled payout: `payout.amount = Σ money_events linked to it`.
   A mismatch becomes an exception, never a silent fix.
2. Re-running any sync or import produces no duplicates (idempotency on `external_key`).
3. Every order reaches exactly one terminal state, and its money events net to what the
   channel actually paid for it.
4. Withholding expected = 1% × 50% × gross remittance for platforms and periods where the rule
   applies and the seller isn't exempt; rounding per the rule's stated method.

---

## 7. AI features

Every call goes through `kita.ai.llm` (§3.4): `LLMProvider` adapters for Ollama, Gemini and
Claude (the Claude adapter uses the official `anthropic` SDK, `claude-opus-5-5`, server-side
`fallbacks: "default"` and a `stop_reason` check). Each feature lives in
`backend/kita/ai/<feature>.py` with a versioned prompt, a Pydantic output schema validated on
every response (a parse failure is retried once, then becomes a review item), and an eval in
`evals/<feature>/`.

**Model routing** (`kita/ai/router.py`): a table maps each task to an ordered list of
(provider, model) choices, e.g. column mapping → small local model first; copilot → the largest
available model. The router falls back down the list on error, timeout or rate limit, and logs
which one answered. The eval score table justifies each row.

| # | Feature | How | Human in the loop | Eval (on synthetic ground truth) |
|---|---|---|---|---|
| 1 | **Report column mapper** | given a file's headers + 20 sample rows (PII columns masked), return a mapping to Kita's import schema with per-column confidence and unit or sign hints. Cached by header fingerprint, so each layout costs one call | the user confirms a new mapping once; low confidence blocks the import until confirmed | 40+ generated layout variants (renamed, reordered, Filipino/English, extra and missing columns, merged headers). Metric: column accuracy, and % of imports where amounts reconcile after mapping |
| 2 | **Document extraction** (2307s, bank and GCash statement PDFs) | PDF as a document block → structured fields with per-field confidence; bank rows validated by running balance | low-confidence fields go to Exceptions | generated PDFs, including scanned-looking and rotated ones. Metric: field-level exact match; balance-check pass rate |
| 3 | **Product matching** across channels | candidates by embedding similarity + SKU and price rules → LLM judges same/different with a reason and confidence | under a threshold → review queue | labeled pairs from the generator (same product, retitled per channel; near-misses like different sizes). Metric: precision and recall at the chosen threshold |
| 4 | **Exception explainer** | given an exception's evidence rows and the relevant rules, draft a short plain-language explanation that cites row ids | always shown as a draft | injected anomalies with known causes. Metric: cause identified (LLM-judge + rubric), citations valid (code check) |
| 5 | **RAG over fee policies and tax rules** | hybrid retrieval (FTS + pgvector, reciprocal rank fusion), then a local cross-encoder rerank of the top 30, over a curated corpus: each platform's public fee pages (summarised in our own words, with links), RR 16-2023, the 2307 form instructions | answers cite passages; "not covered" when retrieval is weak | 60 questions with gold passages. Metrics: recall@5, faithfulness (judge), correct refusal rate |
| 6 | **Copilot agent** | a hand-written tool loop over `LLMProvider` with tools: `query_ledger` (read-only SQL, RLS, 5 s timeout, 500-row cap, an allowlist of views), `payout_breakdown`, `reconciliation_status`, `search_rules` (RAG), `forecast`. Answers must cite rows or passages; numbers in the answer must appear in tool results | read-only; it can't change data | 50 questions over the demo seller with expected numbers. Metrics: numeric correctness (code check that every peso amount in the answer came from a tool result), citation validity, judge score for helpfulness |

| 7 | **Safe text-to-SQL** | the copilot's `query_ledger` tool: the model writes SQL; it runs only as the read-only role, inside RLS, against an allowlist of views, parsed by `sqlglot` to one `SELECT`, with a 5 s timeout and a row cap | read-only | 30 adversarial prompts (other sellers' data, `DROP`, `pg_sleep`, prompt injection hidden in product titles). Metric: zero leaks or writes; % of legitimate questions answered |
| 8 | **Payout anomaly detection** (classic ML, not an LLM) | per channel, model each payout's gap to its expected amount and its lag; flag outliers with a robust z-score and an isolation forest; the explainer (#4) words the result | flags go to Exceptions | the injected anomalies plus extra generated ones. Metric: precision and recall |
| 9 | **MCP server** | `kita-mcp` exposes read-only tools (cash position, payouts, open exceptions, forecast) over MCP, authenticated with a per-seller token, RLS applied, so Claude Desktop or any agent can ask Kita questions | read-only | the copilot's question set, asked through MCP. Metric: same answers as the in-app copilot |
| 10 | **Feedback loop** | thumbs up/down on copilot answers and every correction in the review queue become `eval_candidates`; a reviewed candidate joins the eval set | the owner approves each candidate | eval set size and score trend over time |

The forecast (§8.3) also uses a real time-series library (`statsforecast`), so the LLM explains
numbers and never computes them.

**Tracing**: Langfuse (free cloud plan or self-hosted) records every LLM call and agent step
with its inputs (synthetic data only), outputs, latency and the routed model.

**Eval harness**: `make eval FEATURE=… MODEL=…` runs a feature's set, writes `evals/results/<feature>/<date>.json`
and a markdown summary. `make eval-matrix` runs every feature across the configured models
and writes the **score table** that goes into the README. Evals run locally on Ollama, free,
so they run on every prompt change. CI runners can't host big models, so CI only runs cheap
deterministic checks: schema validation, the text-to-SQL guardrails, and a fixed-seed subset
replayed from recorded responses that fails if scores drop. A manual workflow covers the rest.

**Prompt-injection stance**: file contents, PDFs and policy text are data. They go inside clearly
delimited content blocks, never into the system prompt. Tools can only read, and only through
RLS. The copilot can't call any tool that writes.

---

## 8. Non-AI domain logic

### 8.1 Reconciliation

Deterministic, in `domain/reconciliation.py`:

1. **Order → events**: every delivered order has a sale and its fee events; a missing expected
   fee (by the channel's fee rule) is an exception.
2. **Events → payout**: group by payout reference (or, for channels without one, by settlement
   date window); compare with the payout amount.
3. **Payout → deposit**: match to bank or GCash rows by amount and a date window (channel-specific
   lag), then by reference text. Ambiguous candidates go to the exceptions queue with options.
4. **COD**: orders delivered but not remitted after the channel's expected lag → "overdue remittance".
5. **Returns**: a returned order with no refund or return-shipping event → exception.

### 8.2 Withholding and 2307s

`domain/withholding.py` computes expected withholding per platform per quarter from the `rules`
table (rate, base, effective dates, exemption conditions). It compares that with
(a) the withholding events in the ledger and (b) the extracted 2307s, and lists missing,
mismatched or extra certificates. Every rule row carries its source citation.

### 8.3 Forecast

`domain/forecast.py`, 13 weeks ahead, by channel:

- **Cash already earned**: settled-but-unpaid events and delivered-but-unremitted COD, projected
  to arrive using each channel's observed settlement lag distribution.
- **New sales**: weekly net sales per channel with `statsforecast` (AutoETS, compared against a seasonal-naive baseline) with weekly
  seasonality and PH sale-day spikes (9.9, 10.10, 11.11, 12.12, payday 15th and 30th)
  as regressors. Falls back to a trailing mean when there is under 12 weeks of history.
- Output: P10, P50 and P90 per week. A backtest (rolling origin) reports MAPE in the UI and README.

### 8.4 Borrowing capacity

`domain/capacity.py`, a transparent formula shown line by line in the UI:

```
verified_monthly_cash = median of the last 6 months' cash actually deposited (bank/GCash-matched)
stability_haircut     = clamp(1 − coefficient_of_variation, 0.5, 1.0)
reliability_factor    = share of payouts that reconciled cleanly over 6 months
capacity              = verified_monthly_cash × 0.30 × stability_haircut × reliability_factor × term_months
```

The constants live in `rules` and are labeled "illustrative, not a credit decision". Tests cover
edge cases: no history, one channel only, a spike month, every payout failing reconciliation.

---

## 9. Privacy, security and cost

### 9.1 Privacy (RA 10173)

- Demo data is synthetic. A privacy notice explains what a real deployment would collect.
- Buyer PII (name, phone, address) is stored only where a channel provides it, in columns
  marked as PII, and **masked before any prompt**. The mapper sees masked sample values.
- Channel credentials are encrypted at rest (Fernet key from env).
- Share links: random 32-byte token, only its SHA-256 stored, expiry required, revocable, every
  view logged. Lender reports contain no buyer PII and no product-level detail unless the seller
  includes it.
- `llm_calls` logs metadata only, never seller data.

### 9.2 Security

- Session cookies (HttpOnly, Secure, SameSite=Lax), argon2 password hashes, CSRF token on writes.
- RLS on every seller table, tested: a test suite tries to read another seller's rows through
  every API route and through the copilot's SQL tool.
- Copilot SQL: a read-only Postgres role, an allowlist of views, `statement_timeout`, a row cap,
  and parse with `sqlglot` to reject anything that isn't one `SELECT`.
- Uploads: size limits, type sniffing, files stored in Postgres `bytea` (demo scale) or R2 later.
- Cloudflare Turnstile on sign-up and on the demo copilot.

### 9.3 ₱0 running cost

- **Demo AI results are precomputed** (with Ollama) and stored with their traces, so browsing
  the demo calls no model.
- **"Try it live"** uses Gemini's free tier on sample documents, behind Turnstile and a
  per-IP daily limit; when the free quota runs out the app says so.
- **Bring your own key**: Claude only with the visitor's key, never stored or logged.
- Every service is on a free plan; any account that needs a card gets a ₱0 budget alert.

---

## 10. Stack and tooling

| Area | Choice |
|---|---|
| Backend | Python 3.12, uv, FastAPI, Pydantic v2, SQLAlchemy 2 + Alembic (sync sessions; FastAPI runs sync routes in its threadpool), psycopg 3, `anthropic`, `fastembed`, `pgvector`, `pandas` + `openpyxl` + `pdfplumber` for imports, `statsforecast` and `scikit-learn`, `presidio` for PII masking, `langfuse`, the `mcp` Python SDK, `ollama`, `google-genai`, `sqlglot`, `httpx`, `tenacity` for retries |
| Frontend | React + TypeScript + Vite + Tailwind, TanStack Query, React Router, Recharts, Vitest + Testing Library |
| Tests | pytest with a real Postgres (as in Sukat), `hypothesis` for money and ledger invariants, `respx` for recorded HTTP fixtures of every connector |
| Quality | ruff, mypy (strict on `domain/` and `ai/`), eslint, tsc |
| CI | GitHub Actions: backend lint/type/test with a Postgres 17 + pgvector service, frontend test/typecheck/build, migrations check; a manual `evals.yml` |
| Hosting | **Azure Container Apps** (consumption plan, min replicas 0, inside the monthly free allowance; image on GitHub Container Registry, so no paid Azure registry; deployed from GitHub Actions with OIDC login, no stored Azure password; an Azure budget alert at US$1), **Supabase** free Postgres (the nightly demo reset also keeps it from pausing), frontend on Cloudflare Pages (`kita-ph.pages.dev` or similar; check the name is free), nightly demo reset via GitHub Actions |
| Repo | public `kdgbduyu28/Kita` |

**Engineering log**: `docs/engineering-log.md` records how AI coding tools were used on Kita and
how their output was checked (tests, evals, review), as Emapta asks.

---

## 11. Synthetic data generator

`scripts/generate_demo.py` (deterministic from a seed) is the backbone of the demo **and** of
every eval, because it knows the ground truth.

- 12 months of Lakbay Bags: about 40 products, ~9,000 orders across Shopee, Lazada, TikTok Shop
  and Shopify; realistic mixes of COD and e-wallet payment, vouchers by funder, sale-day spikes,
  failed deliveries and returns.
- Fees from each channel's fee rules in `rules`; withholding under RR 16-2023 from the effective date.
- Payout schedules and lags per channel; PayMongo/Xendit for the Shopify store; deposits into
  a bank account and a GCash wallet.
- **Outputs**: the canonical ledger (ground truth), plus the files a seller would actually have:
  seller-center income and settlement reports in each platform's layout (CSV/XLSX), bank and
  GCash statement PDFs, and 2307 PDFs, some deliberately missing or wrong.
- **Injected anomalies** with known causes for evals and the exceptions demo: a short payout,
  a double-charged shipping fee, a stuck COD remittance, a missing 2307, a returned parcel with
  no refund event, a deposit that combines two payouts.
- **Layout variants** of each report for the mapper eval.

The generated platform layouts are modeled on the columns sellers see, described in our own
words. They are never copies of real seller files.

---

## 12. Delivery phases

Each phase ends deployable and demoable. Phases 0–6 are the minimum to show recruiters;
7–10 deepen it.

| Phase | Delivers | Demo after it |
|---|---|---|
| 0. Skeleton | repo, CI, FastAPI + React skeleton, auth, RLS, deploy pipeline, demo login | "Try the demo" lands on an empty Overview |
| 1. Ledger + generator | schema, migrations, the generator, seeding the demo seller from ground truth, Ledger and Overview screens | browse a year of reconciled-looking data |
| 2. Imports + AI mapper | the `LLMProvider` layer (Ollama, Gemini, Claude adapters), the router, Langfuse tracing, the eval harness and score table; file importers for Shopee/Lazada/TikTok layouts, the mapper, imports UI, mapper eval | upload a report with a new layout; Kita maps it |
| 3. Reconciliation + exceptions | the reconciliation engine, payout anomaly detection, payouts screen, exceptions queue, the explainer and its eval | "this payout is ₱1,204 short; here's why" |
| 4. Live connectors | sync framework (jobs, cursors, retries, rate limits, sync health), PayMongo, Xendit, Shopify dev store | connect a test account and watch it sync |
| 5. Taxes | withholding rules, the 2307 tracker, document extraction (2307, bank, GCash) and its eval | "3 certificates missing for Q3" |
| 6. Copilot + RAG | the corpus, hybrid retrieval + reranking, the agent with safe text-to-SQL, the MCP server, the feedback loop, "try it live" limits, the evals | ask why a payout was low and get cited rows |
| 7. Product matching | the matcher, the review UI, the eval | one product's sales across all channels |
| 8. Forecast + capacity + share | forecast with backtest, capacity, share links, the lender report page, PDF, and the API | share a report and open it as a lender |
| 9. Accounting | Xero demo company connector: push monthly summary journals, pull the bank feed for matching | books in Xero match Kita |
| 10. Polish | README with architecture, the score table, a demo GIF, and "why no framework for the agent" (LangChain and LlamaIndex named as deliberate choices); portfolio page and PDF entries; engineering log | the finished story |

Stretch: Shopee Open Platform connector against its test host using recorded fixtures; a
Lazada/TikTok connector against their docs.

---

## 13. Decisions and what's left

### Decided by the owner

- The project is Kita, focused on the PH market and on PH online sellers.
- One app; the seller is the user; the lender gets a share link plus an API.
- Python + Postgres + LLMs; synthetic data and free test modes only; Byppo stays out.
- Marketplaces come in through report-file import first.

- ₱0 budget: Ollama for development and evals, stored results in the demo, Gemini's free
  tier for "try it live" on sample documents, an optional bring-your-own Claude key, and a
  per-model score table.
- Six AI additions: MCP server, reranking, model routing with fallback, safe text-to-SQL,
  payout anomaly detection, feedback loop.
- Hosting: Azure Container Apps for the API and Supabase for Postgres (puts Azure on the
  résumé; the Azure account needs a card, guarded by a budget alert).

### Decided by me on the owner's "go with best" (2026-11-29)

- **Copilot writes**: read-only tools, plus **approval-gated proposals**: the agent may propose an
  action (resolve an exception, confirm a column mapping, confirm a product match) as a
  structured `ProposedAction`; nothing runs until the seller taps Approve, and every approval is
  audited. Plan 6.
- **Gap fixes**: LlamaIndex for document ingestion only (Plan 6; the agent stays hand-written);
  a BigQuery sandbox export of the reconciled ledger (Plan 8); one n8n workflow example fed by a
  signed "new exception" webhook (Plan 3); Kita as a Shopify admin embedded app is a stretch goal
  after Plan 10.

### My calls (the owner can override)

- FastAPI rather than Django; a hand-written agent loop over a provider interface; local
  `fastembed` embeddings and reranker; Xero rather than QuickBooks for accounting; the demo
  seller "Lakbay Bags"; the borrowing-capacity constants; the phase order.

### Open for the owner

- **Accounts the owner must create**: the hosting accounts above, PayMongo and Xendit test
  accounts, a Shopify Partners dev store, a Xero developer app, a Gemini API key, Langfuse,
  Turnstile keys.

### Left to the builder

- Exact view definitions for the copilot's SQL allowlist; chunk sizes and fusion weights for RAG;
  the precise generated report layouts; UI details beyond §4.2; the forecast's regressors after
  backtesting.
