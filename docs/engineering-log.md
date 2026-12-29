# Engineering log

How AI coding tools were used on Kita, and how their output was checked.

## 2026-11-29 — Plan 1: foundation

**Produced with Claude Code:** the design doc and Plan 1, then the backend (schema and
migrations, RLS, auth, the demo generator, Overview and Ledger APIs), the frontend pages, and
the CI and deploy workflows, following the plan task by task.

**Design checks before any code:** a builder-style review of the design caught three problems
that would have shipped otherwise:
- the web app and API on different domains would have made session cookies third-party, so
  they'd be blocked in many browsers → `/api/*` goes through a Cloudflare Pages Function;
- payouts and platform vouchers were modeled as money events *and* as their own records,
  which would double-count → one home each;
- Supabase's Data API exposes the `public` schema to anonymous clients, and the auth tables
  have no RLS → all tables live in schema `kita`, with a test that `anon` has no access.

**Caught while writing:** a policy of `current_setting(...)::uuid` errors once a pooled
connection has had the setting cleared (it reads `''`, not NULL) → `NULLIF(..., '')::uuid`.

**How it's checked:** tests against a real Postgres, including cross-seller RLS tests for the
tables and API routes, generator invariants (every payout equals the sum of its events, except
the planted short payout), property tests on money parsing, and a determinism check on the
generator.

## Plan 10: approval-gated proposals

- *Propose, don't act.* The copilot keeps read-only tools and gains `propose_action`, which only
  validates a draft. Approving runs `kita/domain/actions.py`, the same executors the Exceptions,
  Products and Share buttons now call, so a suggestion can never do something a button wouldn't.
- *Ids must have been seen.* A proposal's exception or match id must be a ref a tool returned in
  the same answer. That blocks invented ids and ids planted in a document or listing title.
- *Code writes the summary.* The text the seller approves comes from the validated args and the
  current row, never from the model; the model's reason is shown separately and labelled.
- *Share tokens stay unstored.* An approved lender link returns its URL once in the approve
  response; the stored result keeps only the link id.
- *Fixed in passing:* migration 0007 granted `kita_app` only SELECT on `mcp_tokens`, so creating
  an MCP token would have failed; 0011 grants INSERT and `UPDATE (revoked)`.
- Rejected proposals become eval candidates; the copilot eval gained three proposal cases.

**Not yet verified:** the test suites haven't been run yet. The owner works with builds deferred
until a verification pass, and this machine has no Docker or local Postgres yet.

## 2026-11-29 — Plans 2–9

Built in one long session, plan by plan, each committed separately: report imports and the
column mapper with the provider layer and eval harness (2), reconciliation and the exceptions
queue (3), RR 16-2023 and 2307s (4), the copilot with RAG, safe text-to-SQL, MCP and feedback (5),
forecast, capacity and lender sharing (6), product matching (7), live connectors and the job
queue (8), and Xero (9).

**Decisions made while building, with reasons:**
- *Taxes before connectors.* Connectors can only be checked against the owner's test accounts;
  taxes are self-contained and the most PH-specific part. Plans are numbered in build order.
- *Verified a fact before encoding it.* RR 16-2023's effective date was checked against KPMG and
  PwC summaries (2024-01-11; RMC 8-2024 gave platforms 90 days from 2024-01-15) and the rule's
  `effective_from` corrected from an assumed 2024-01-01.
- *Provider-neutral tool calling.* Native tool-calling APIs differ by provider; the agent asks
  for one schema-validated step at a time through the same `complete_json` every feature uses,
  so Ollama, Gemini and Claude all work, and a scripted fake provider can test the loop.
- *statsforecast as an optional group.* It pulls numba, too heavy for a 0.5 GiB container. The
  nightly job precomputes forecasts; the API falls back to a labeled baseline.
- *Read-only role hardening.* The copilot's role lost access to every `kita` table except
  through `copilot.*` security-invoker views, and to channel credentials by column grants.
- *Event keys shared with the importer.* The generator's event keys were changed to the
  importer's `{order}:{type}` scheme, so importing a platform report over the demo ledger finds
  the existing events instead of double-counting them.

**Caught while writing:** a savepoint rollback already undoes `SET LOCAL`, so resetting roles in
a `finally` after a failed query would itself fail on the aborted savepoint; reports quoting
"buyer" in their own disclaimer would trip the no-buyer-data test; marketplace listings matched
by SKU would have been double-counted on the Products page.

**Not yet verified:** nothing above has been run. The first verification pass needs Docker (or
Postgres 17 with pgvector), `uv sync`, `npm install`, then `make test`, `make lint` and a
browser check of every page. External APIs (PayMongo, Xendit, Shopify, Xero, Gemini) are written
from their public docs and are unverified until the owner's test accounts exist.

## First verification pass (2026-11-29)

Run against Postgres.app 17.10 + pgvector 0.8.2 (`scripts/pg.sh`). Results: 183 backend tests,
15 frontend tests, ruff, mypy and `tsc -b` all pass; every page checked in a browser on the seeded
demo (9,663 orders, 42 exceptions); a lender link opened as JSON, web page and PDF.

Found and fixed: `SUM(bigint)` returning Decimal in the anomaly code; mcp 2.x renaming `FastMCP`
to `MCPServer` (the MCP server would not have started); the peso sign missing from PDF fonts;
`Waterfall.tsx` and `waterfall.ts` colliding on a case-insensitive disk; dev share links pointing
at the API port; one test using a shop name shorter than the validator allows.

Still unverified: AI features against a real model (no Ollama installed), live connectors.

## 2026-12-25 — Money accuracy pass

A read-through of every path that turns a file or a payment into a peso amount. What changed:

- *Reports.* One order on several rows (one per item, or a sale and later its refund) keeps every
  row. A row that disagrees with the ledger is shown and left out instead of being dropped quietly.
- *Live payments.* PayMongo and Xendit payments use Manila dates and their own ids, and only pesos
  are accepted.
- *Reconciliation.* A deposit that names a payout goes to that payout. A deposit is only "missing"
  when the bank statement covers its dates. Open problems follow the data; closed ones reopen if
  they come back, unless the seller closed them.
- *One owed total.* Overview, forecast and the lender report share `owed_by_channel`.
- *AI.* `kita/ai/amounts.py` checks explanations as well as copilot answers, and a number the model
  typed into its own query or proposal is not evidence.

**Not yet verified:** none of this has been run. It was written by reading; CI is the first run.
Ledgers filled before this pass aren't repaired by it (see 2026-12-28).

## 2026-12-28 — Repairing earlier report imports

Before 25 December the importer kept one amount per order and type in a channel, so a second item
or a later refund was lost. `kita/imports/repair.py` reads the stored file again and compares it
with the ledger; the seller sees the missing rows and the change in the total before adding them.

- *Matching.* Per order, date and type. The ledger is complete when it holds the report's total. It
  is missing rows when it holds exactly one of the report's row amounts under the old `order:type`
  key. Anything else is a conflict and nothing is added for that order.
- *No list of "affected" imports.* Nothing stored says which version read a file, so Kita offers a
  check for every earlier report instead of guessing.
- *Exact copies of a row* count once, as in a new import; otherwise a repaired ledger would
  conflict with the next overlapping report.
- *Order numbers.* Older imports kept `'123`, `="123"` and `123.00` as they stood in the file. New
  imports now look an order up under those spellings too and use the ledger's, so an overlapping
  report no longer counts it twice. An order that already stands under two is left out and shown.
  The TikTok sync gives such an order its plain number before matching it.
- *Trace.* Added events carry `meta.repair` with the import and the day. No migration was needed.

**Verified:** the import and repair tests (64) pass on Postgres 16. The page has not been opened in a
browser.

## 2026-12-28 — Rebuilding the demo: 19 s to 7 s

`reset_demo` loads about 80,000 rows and then reconciles, forecasts and matches them in the same
transaction. Autovacuum hadn't seen the rows yet, so Postgres still planned for empty tables: a join
of payouts and money events ran as a nested loop, one payout at a time (0.38 s), where a hash join
takes 0.02 s. `refresh_statistics` now runs `ANALYZE` right after loading. The nightly job and every
test that starts from the demo gain from it. Times are from one Mac with two runs side by side.
