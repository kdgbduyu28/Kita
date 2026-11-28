# Kita Plan 2: Report imports, AI column mapper, provider layer and evals

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use `- [ ]`.

**Goal:** A seller uploads a Shopee, Lazada or TikTok Shop settlement report in any column layout. Kita maps the columns (known layout → rules → LLM), shows the mapping for review, and imports the rows as money events that reconcile row by row. An eval harness scores each mapper route on generated layout variants and writes a per-model score table.

**Architecture:** `kita/ai/` holds a provider-neutral `LLMProvider` interface (Ollama, Gemini, Claude adapters), a router that tries routes in order with fallback, and an `llm_calls` log. `kita/imports/` holds the canonical import schema, a header fingerprint, the rules mapper (synonyms + fuzzy match), the LLM mapper, and a deterministic importer. The demo generator gains report renderers and layout variants, which feed both the demo's sample files and the evals.

**Tech Stack:** adds `httpx` (Ollama REST), `google-genai` (Gemini), `anthropic` (Claude), `openpyxl` (XLSX), `python-multipart` (uploads), `rapidfuzz` (header fuzzy matching).

**Spec:** `docs/superpowers/specs/2026-11-29-kita-design.md` §3.2, §3.4, §7 (#1, routing, eval harness), §9.

## Global Constraints

- Plan 1's constraints all hold (centavos, schema `kita`, RLS, Manila dates).
- The LLM never computes an amount. The mapper only names source columns and sign conventions; the importer does all the arithmetic in code.
- Only masked sample values go into a prompt: any column whose values look like a person's name, phone or address is replaced by `<masked>` before prompting.
- Gemini is used only on synthetic sample files (`imports.source = 'sample'`). A real upload never routes to Gemini.
- Claude runs only with a key supplied per request (`X-Claude-Key` header), never stored or logged. Model `claude-opus-5-5`, server-side fallbacks `"default"`.
- Every LLM call writes one `llm_calls` row: task, provider, model, prompt version, tokens, latency, outcome. No prompt text or seller data.
- Mapping confidence below **0.8** on any required field puts the import in `needs_review`.
- Owner preference: write without running builds/tests mid-development; commit locally, no push.

## Review Focus

1. **The same file uploaded twice**: second upload is detected by SHA-256 and re-importing creates no duplicate events (idempotent on `(channel_id, external_key)`). Test in Task 5.
2. **A row whose components don't add up to its net**: rejected with a reason, the rest import. Test in Task 5.
3. **An LLM returning invalid JSON or a column that doesn't exist**: one retry, then the next route; never a 500. Test in Task 2/4.
4. **A file with merged/blank header rows or a BOM**: header row detection skips them. Test in Task 3.
5. **Peso cells in mixed formats** (`"₱1,234.00"`, `"(95.00)"`, `"-95"`, blank): parsed via `parse_php`; blank is 0 only for optional fields. Test in Task 5.

---

### Task 1: Canonical import schema, fingerprints, `imports` + `column_mappings` + `llm_calls` tables

**Files:** `kita/imports/schema.py`, `kita/imports/fingerprint.py`, `migrations/versions/0004_imports_ai.py`, `kita/models/imports.py`; tests `tests/imports/test_schema.py`.

**Interfaces (produces):**
- `TargetField` StrEnum: `order_external_id` (required), `settled_on` (required), `gross` (required), `seller_voucher`, `commission`, `transaction_fee`, `service_fee`, `shipping_fee`, `shipping_subsidy`, `return_shipping`, `refund`, `withholding_tax`, `net` (required). `FIELD_EVENT_TYPE: dict[TargetField, EventType | None]`.
- `ColumnMapping(BaseModel)`: `field: TargetField`, `source: str | None`, `negate: bool`, `confidence: float (0–1)`. `Mapping(BaseModel)`: `columns: list[ColumnMapping]`, `date_format: str` (strptime), `header_row: int`, `method: Literal["known","rules","llm"]`, `route: str | None`. `Mapping.low_confidence() -> list[TargetField]`.
- `fingerprint(headers: list[str]) -> str`: SHA-256 of normalized (lower, stripped, collapsed spaces) headers joined by `|`, order-sensitive.
- Tables (schema `kita`): `imports` (seller RLS; id, channel_id, filename, sha256, content bytea, source `upload|sample`, status `needs_review|ready|imported|failed`, mapping jsonb, rows_total, rows_imported, rows_rejected, rejected jsonb, error, created_at; unique `(seller_id, sha256)`); `column_mappings` (seller RLS; channel_kind, fingerprint, mapping jsonb, confirmed bool; unique `(seller_id, channel_kind, fingerprint)`); `llm_calls` (global, no RLS, kita_app INSERT only; id, task, provider, model, prompt_version, input_tokens, output_tokens, latency_ms, outcome `ok|invalid|error|rate_limited|refused`, created_at).

### Task 2: Provider layer, router and call log

**Files:** `kita/ai/llm.py`, `kita/ai/providers/{ollama,gemini,claude}.py`, `kita/ai/router.py`, `kita/ai/calllog.py`; tests `tests/ai/test_router.py` (fake providers only).

**Interfaces:**
- `class LLMProvider(Protocol)`: `name: str`; `model: str`; `def complete_json(self, *, system: str, prompt: str, schema: type[T]) -> LLMResult[T]`.
- `LLMResult[T]`: `value: T`, `input_tokens: int`, `output_tokens: int`, `latency_ms: int`.
- Errors: `ProviderUnavailable`, `RateLimited`, `InvalidOutput` (all subclass `LLMError`).
- `OllamaProvider(model, base_url="http://localhost:11434")`: POST `/api/chat` with `format` = the JSON schema, `stream: false`, `options.temperature 0`; validates with Pydantic.
- `GeminiProvider(model="gemini-2.5-flash", api_key)`: `google.genai.Client(api_key).models.generate_content(model, contents, config={"system_instruction", "response_mime_type": "application/json", "response_schema": schema})`; 429 → `RateLimited`.
- `ClaudeProvider(api_key, model="claude-opus-5-5")`: `anthropic.Anthropic(api_key).beta.messages.create(..., betas=["server-side-fallback-2026-07-01"], fallbacks="default", output_config={"effort": "low", "format": {"type": "json_schema", "schema": strict_schema(schema)}})`; checks `stop_reason == "refusal"` → `InvalidOutput`; parses the first text block.
- `strict_schema(model: type[BaseModel]) -> dict`: Pydantic JSON schema with every object `additionalProperties: false` and all properties required (`$defs` inlined).
- `Route(provider: LLMProvider, label: str)`; `run_task(task: str, routes: list[Route], *, system, prompt, schema, prompt_version) -> tuple[T, str]`: tries each route; an `InvalidOutput` gets one retry on the same route; any `LLMError` moves to the next; logs every attempt via `log_call`; raises `AllRoutesFailed` if none succeed.
- `routes_for(task: str, *, source: str, claude_key: str | None) -> list[Route]` from `settings`: `KITA_OLLAMA_URL`, `KITA_OLLAMA_MODEL` (default `qwen3:8b`), `KITA_GEMINI_API_KEY`, `KITA_GEMINI_MODEL`. Order: Claude (only if a key was passed), Ollama (if reachable), Gemini (only if `source == "sample"`).

### Task 3: Report renderers and layout variants in the generator

**Files:** `kita/demo/reports.py`; tests `tests/demo/test_reports.py`.

**Interfaces:**
- `BASE_LAYOUTS: dict[str, Layout]` for shopee, lazada, tiktok. `Layout`: `headers: dict[TargetField, str]` (the column title used), `extra: list[str]` (irrelevant columns such as "Buyer Username", "Shipping Address"), `negate: set[TargetField]` (fields shown as positive numbers in the file), `date_format`, `money_style: "plain"|"peso"|"parens"`, `preamble_rows: int`.
- `settlement_rows(truth, kind, payout_id | None) -> list[dict[TargetField, int | str | date]]`: one row per order settled in that payout; `net` = the sum of that order's events in the payout.
- `render(rows, layout, fmt: "csv"|"xlsx") -> bytes`.
- `variant(layout, rng, n) -> tuple[Layout, dict[TargetField, str | None]]`: renames headers (synonym table, English/Filipino, abbreviations), reorders, drops optional fields, adds extra columns, flips negate conventions, adds a preamble; returns the ground-truth mapping.
- `sample_reports(truth) -> dict[str, bytes]`: `shopee-income-nov-2026.csv`, `lazada-statement-nov-2026.xlsx`, `tiktok-settlement-nov-2026.csv` (base layouts) and `shopee-income-new-layout.csv` (a variant), for the demo download links.

### Task 4: Mappers

**Files:** `kita/imports/read.py`, `kita/imports/rules_mapper.py`, `kita/imports/llm_mapper.py`, `kita/imports/detect.py`; tests `tests/imports/test_mappers.py`.

**Interfaces:**
- `read_table(content: bytes, filename: str) -> Table` with `headers`, `rows: list[list[str]]`, `header_row`; finds the header row as the first row with ≥ 4 non-empty cells of which ≥ 60% are non-numeric; strips a UTF-8 BOM.
- `rules_mapping(table, kind) -> Mapping`: synonym dictionary per field (English + Filipino + platform terms) scored with `rapidfuzz.fuzz.token_set_ratio`; confidence = score/100; sign inferred from the sample values (a fee column that is mostly positive → `negate=True`); date format inferred by trying known formats on samples.
- `llm_mapping(table, kind, routes) -> Mapping`: prompt `MAPPER_PROMPT_V1` with the field list, headers and 20 masked sample rows; output schema `MapperOutput` (list of `{field, source, negate, confidence}` + `date_format`); post-validates that each `source` is an actual header (else `InvalidOutput`).
- `detect_mapping(db, table, kind, routes) -> Mapping`: known fingerprint (seller's `column_mappings` or the built-in base layouts) → `method="known"`, confidence 1.0; else rules; if rules has any required field below 0.8 and routes exist → LLM; keep whichever has the higher minimum confidence over required fields.

### Task 5: Importer

**Files:** `kita/imports/importer.py`; tests `tests/imports/test_importer.py`.

**Interfaces:** `apply_import(db, imp: Import, mapping: Mapping) -> ImportResult(total, imported, rejected: list[RejectedRow])`. Per row: parse money with `parse_php` (blank → 0 for optional fields, rejection for required), apply `negate`, parse the date, check `gross + components == net` exactly, else reject with `"components add up to ₱X but net is ₱Y"`. Creates a stub order if the channel has no order with that external id (status `completed`, gross from the row). Inserts events with `external_key = f"{order}:{type}"` using `ON CONFLICT (channel_id, external_key) DO NOTHING`. Saves the confirmed mapping to `column_mappings`.

### Task 6: Imports API and the Channels page

**Files:** `kita/api/imports.py`, `kita/api/demo_files.py`; `frontend/src/pages/Channels.tsx`, `frontend/src/components/MappingReview.tsx`; tests `tests/test_imports_api.py`, `frontend/src/pages/Channels.test.tsx`.

**Interfaces:**
- `POST /api/v1/imports` (multipart: `channel_id`, `file`, optional `source=sample`) → `ImportOut` (id, status, mapping, filename, preview rows ≤ 10). Duplicate SHA-256 → returns the existing import with `duplicate: true`. Files > 5 MB → 413.
- `POST /api/v1/imports/{id}/confirm` body `Mapping` → runs `apply_import`, returns `ImportOut` with counts and rejected rows.
- `GET /api/v1/imports` → the seller's imports, newest first.
- `GET /api/v1/demo/sample-reports` (list) and `/api/v1/demo/sample-reports/{name}` (download) from `sample_reports(generate(7))`, cached in memory.
- Channels page: a channel list with an "Upload report" button per marketplace channel; "Try a sample file" links in demo mode (upload with `source=sample`); a mapping review table (field → dropdown of headers, negate toggle, confidence badge, method label "Known layout" / "Matched by rules" / "Mapped by AI (model)"); Confirm; a result summary with rejected rows. AppShell enables the Channels tab.

### Task 7: Eval harness and score table

**Files:** `evals/__init__.py`, `evals/harness.py`, `evals/mapper/run.py`, `evals/README.md`, `Makefile` targets `eval` and `eval-matrix`; tests `tests/test_eval_harness.py` (with a fake route).

**Interfaces:**
- `EvalCase(id, input, expected)`, `EvalResult(case_id, score: float, passed: bool, detail: dict, latency_ms)`.
- `run_eval(feature, cases, solve: Callable[[case], output], grade: Callable[[case, output], EvalResult]) -> EvalReport` writing `evals/results/<feature>/<route>-<date>.json` and returning a summary (`accuracy`, `pass_rate`, `p50_latency_ms`, `errors`).
- Mapper eval: 40 variants (seeded) across the three platforms. Grades: column accuracy (fraction of fields with the right source), and `reconciles` (importing the variant file with the produced mapping gives zero rejected rows). Routes: `rules`, `ollama:<model>`, `gemini:<model>`, `claude:claude-opus-5-5` (only those configured).
- `make eval FEATURE=mapper ROUTE=rules` and `make eval-matrix` → `evals/results/score-table.md` (one row per route: accuracy, reconcile rate, p50 latency, cost per 1,000 calls at list price).
