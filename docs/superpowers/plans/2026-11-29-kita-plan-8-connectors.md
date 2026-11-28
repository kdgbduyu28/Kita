# Kita Plan 8: Live connectors, sync framework, seller sign-up

**Goal:** A seller signs up, connects PayMongo, Xendit or a Shopify store with test credentials,
and watches Kita sync incrementally: retries on rate limits and server errors, no duplicates,
and a sync-health view showing every run and failure.

**Status note:** the connectors follow each provider's public API docs; they are tested against
recorded responses shaped from those docs, and stay **unverified against the live test APIs
until the owner creates the test accounts** (PayMongo and Xendit test keys, a Shopify Partners dev
store with a custom-app Admin API token).

## Decisions
- **Jobs:** `kita.jobs` polled with `FOR UPDATE SKIP LOCKED`; exponential backoff (30 s × 2ⁿ,
  max 5 attempts); the worker loop runs in the API process when `KITA_WORKER=inprocess`, and as
  `python -m kita.worker` otherwise. `POST /internal/tick` (header `X-Kita-Internal` must equal
  `KITA_INTERNAL_SECRET`) enqueues due syncs (every 6 h) and drains the queue once; a GitHub
  Actions cron calls it so the scaled-to-zero app wakes up.
- **Connector interface:** `fetch(cursor) -> Page(items, next_cursor, has_more)` and
  `normalize(items) -> Batch(orders, events, payouts)`; the framework handles retries
  (`RateLimitedError` honors `Retry-After`), idempotent upserts (`ON CONFLICT DO NOTHING` on
  external ids and event keys), the cursor, and one `sync_runs` row per run.
- **Credentials** are encrypted with Fernet (`KITA_FERNET_KEY`), never returned by the API.
- **Mapping:** PayMongo/Xendit payments become `sale` + `transaction_fee` events on the website
  channel; PayMongo payouts become payouts. Shopify orders become orders and lines.
- **Sign-up** creates a seller, a user and default channels; Cloudflare Turnstile is verified
  when `KITA_TURNSTILE_SECRET` is set; demo accounts can't connect live channels.
