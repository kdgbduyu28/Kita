# Kita Plan 10: Approval-gated copilot proposals

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans.

**Goal:** The copilot can suggest a small, reversible change ("ignore the unusual-payout flag on
LAZADA-PO-00031", "confirm that this TikTok listing is the Weekender Duffel", "make a 30-day link
for BPI") and the seller approves or rejects it. The model never writes anything; code does,
after a human click.

**Architecture:**
- The agent keeps read-only tools. A new pseudo-tool `propose_action(kind, args, reason)` only
  *validates* a draft and returns it; nothing is stored until the answer is saved.
- `kita/domain/actions.py` holds the executors the endpoints already used (resolve an exception,
  decide a listing match, create a share link, rerun reconciliation), so a proposal and a button
  click run the same code. Endpoints become thin wrappers.
- `kita.copilot_proposals` (seller RLS): `id, message_id, kind, args jsonb, summary, reason,
  status (pending|approved|rejected|expired|failed), result jsonb, decided_by, decided_at,
  expires_at, created_at`.
- `POST /copilot/proposals/{id}/approve` re-validates against current state, runs the executor in
  the request's transaction and stores the result; `/reject` marks it rejected.

**Guardrails:**
- Allow-list of four kinds; anything else is refused at the tool step.
- Ids in a proposal must be refs some tool returned in the same answer (`exception:…`,
  `match:…`), so the model can't act on rows it never looked at or on ids in injected text.
- The summary the seller approves is written by code from the validated args, not by the model;
  the model's `reason` is shown separately as "Copilot's reason".
- At most 3 proposals per answer; proposals expire after 24 hours; approving twice is a 409;
  state that changed since (exception already resolved) marks it `failed` with the reason.
- The MCP server stays read-only.

## Tasks
1. Migration 0011: `copilot_proposals` + RLS; also grant `INSERT, UPDATE (revoked)` on
   `kita.mcp_tokens` to `kita_app` (0007 granted only SELECT, so token creation would fail).
2. `kita/domain/actions.py`: `ActionError(status, message)`, `resolve_exception`,
   `decide_match`, `create_share_link`, `rerun_reconciliation`; `PROPOSAL_KINDS` with an args
   model, a validator and a summary function per kind; `execute(db, user, kind, args)`.
3. Endpoints in recon, products and lender call the executors.
4. Agent: `pending_matches` read tool (refs `match:<id>`), `propose_action` handling, cap, refs
   check; `CopilotAnswer.proposals`. API stores proposals with the message and returns them.
5. `POST /copilot/proposals/{id}/approve|reject`, `GET /copilot/proposals?status=`.
6. Copilot page: proposal cards with code-written summary, the model's reason, Approve / Reject,
   result (share link URL shown once).
7. Tests: proposal for an id never returned is refused; approve executes and is idempotent (409);
   stale state → failed; expired → 410; another seller's proposal → 404; unknown kind refused.
