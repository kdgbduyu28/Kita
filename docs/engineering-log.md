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

**Not yet verified:** the test suites haven't been run yet. The owner works with builds deferred
until a verification pass, and this machine has no Docker or local Postgres yet.
