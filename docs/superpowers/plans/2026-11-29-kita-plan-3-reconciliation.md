# Kita Plan 3: Reconciliation, payout anomaly detection, exceptions queue

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use `- [ ]`.

**Goal:** Kita checks every payout against its events and the bank or GCash statement, finds the five planted problems in the demo (and real ones in imports), flags statistically unusual payouts, explains each problem in plain language, and lets the seller resolve or ignore it. New exceptions can be pushed to n8n through a signed webhook.

**Architecture:** Deterministic checks in `kita/domain/reconciliation.py` write idempotent rows to `exceptions` (unique per seller, kind and key) and `payout_deposit_matches`. `kita/domain/anomaly.py` adds a robust z-score (median/MAD) over each channel's payout history. `kita/ai/explainer.py` drafts explanations through the router, with a deterministic template fallback so the demo explains everything at ₱0. `kita/integrations/webhook.py` signs and posts new exceptions.

**Spec:** §7 (#4 explainer, #8 anomaly detection), §8.1, §13 (n8n example).

## Global Constraints

- Plans 1–2 constraints hold. Amounts in exceptions come from SQL; the explainer may only cite ids present in the evidence it was given (validated), and never states a peso amount that isn't in the evidence.
- Detection is idempotent: running reconciliation twice creates no duplicates; an open exception that is no longer detected becomes `resolved` with note "no longer detected".
- Deposit matching windows: bank deposits `paid_on` to `paid_on + 3 days`, GCash same day to `+1`. Exact amount first, then two consecutive payouts of one channel summing to one deposit (`combined`).
- COD remittance is "stuck" when a completed COD order's events are unpaid **14+ days** after completion.
- Anomaly flag: `|robust z| ≥ 3.5` on a payout's amount within its channel, with ≥ 8 payouts of history; severity `low`.
- Webhook: only if `KITA_WEBHOOK_URL` is set; body JSON; header `X-Kita-Signature: sha256=<hex HMAC of body with KITA_WEBHOOK_SECRET>`; 3 s timeout; failures logged, never raised.
- Demo explanations are template-generated at seed time (`method = "template"`); the "Ask AI to explain" button routes through Ollama / bring-your-own Claude / Gemini (demo data is synthetic, so Gemini is allowed for demo sellers).

## Review Focus

1. **A deposit that matches two payouts by amount** (two same-amount payouts in one window): each deposit is used once; the earlier payout gets the earlier deposit. Test in Task 2.
2. **Re-running reconciliation after the seller fixed something**: the old exception auto-resolves. Test in Task 2.
3. **A seller with too little history for anomaly detection**: no anomaly flags, no errors. Test in Task 3.
4. **An LLM explanation citing an id that isn't in the evidence**: rejected, then template fallback. Test in Task 4.
5. **Resolving an already-resolved exception, or another seller's**: 409 / 404. Test in Task 5.

---

### Task 1: Tables
`migrations/versions/0005_reconciliation.py`, `kita/models/recon.py`.
- `exceptions` (seller RLS): `id, kind, key, severity (high|medium|low), status (open|resolved|ignored), title, amount_centavos, channel_id null, evidence jsonb ({"payout_ids":[], "order_ids":[], "event_ids":[], "bank_txn_ids":[]}), explanation text null, explanation_method (template|llm) null, explanation_route null, detected_on date, resolved_at null, resolution_note null`; unique `(seller_id, kind, key)`.
- `payout_deposit_matches` (seller RLS): `payout_id unique, bank_txn_id, method (exact|combined), created_at`.

### Task 2: Reconciliation engine
`kita/domain/reconciliation.py`; tests `tests/test_reconciliation.py` (on the full demo: each of the five planted anomalies is found exactly once with the right kind; a hand-built shop for the edge cases).
- `ExceptionDraft(kind, key, severity, title, amount_centavos, channel_id, evidence)`.
- `check_payout_sums(db) -> list[ExceptionDraft]` (kind `payout_mismatch`, amount = sum − payout, title "₱X short" / "₱X over").
- `match_deposits(db) -> tuple[int, list[ExceptionDraft]]` (writes matches; kind `missing_deposit` for payouts older than their window with no match).
- `find_stuck_cod(db, today) -> list[ExceptionDraft]` (`stuck_cod`), `find_missing_refunds(db)` (`return_without_refund`), `find_duplicate_fees(db)` (`duplicate_fee`: more than one event of the same fee type on one order).
- `run_reconciliation(db, today: date) -> ReconSummary(created, still_open, auto_resolved, matched_deposits)`: runs all checks plus anomaly detection, upserts, auto-resolves, returns counts; newly created rows get template explanations; returns new exception ids for the webhook.

### Task 3: Payout anomaly detection
`kita/domain/anomaly.py`; tests `tests/test_anomaly.py`.
- `robust_z(values: list[int]) -> list[float]` (median and MAD × 1.4826; MAD 0 → all zeros).
- `unusual_payouts(db) -> list[ExceptionDraft]` (`unusual_payout`, severity low, title "Unusually low/high Lazada payout").

### Task 4: Explanations
`kita/ai/explainer.py`; tests `tests/ai/test_explainer.py`.
- `template_explanation(draft_or_row) -> str` per kind.
- `Explanation(BaseModel)`: `summary`, `likely_cause`, `suggested_action`, `cited_ids: list[str]`.
- `explain(db, exc: ExceptionRow, routes) -> Explanation`: builds evidence JSON (ids, dates, types, amounts as pesos; no buyer data), `run_task("explain_exception", …, validate=cites only evidence ids)`.

### Task 5: Webhook + n8n example
`kita/integrations/webhook.py`, `integrations/n8n/payout-discrepancy.json`, `integrations/n8n/README.md`; tests `tests/test_webhook.py` (signature verifies; disabled when unset; errors swallowed).

### Task 6: APIs and pages
`kita/api/recon.py`: `POST /reconciliation/run`, `GET /exceptions?status=`, `POST /exceptions/{id}/resolve {status, note}`, `POST /exceptions/{id}/explain`, `GET /payouts?channel_id=&status=`, `GET /payouts/{id}` (breakdown by event type, the orders, the matched deposit). Seed runs reconciliation. Frontend: `pages/Payouts.tsx`, `pages/Exceptions.tsx`, Overview's exceptions card shows the open count; AppShell enables both tabs.
