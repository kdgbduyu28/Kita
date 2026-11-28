# Kita Plan 1: Foundation (skeleton, ledger, demo data) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deployed Kita where "Try the demo" signs you in as the synthetic seller Lakbay Bags and shows a year of PH multi-channel sales in an Overview waterfall and a filterable Ledger, all isolated per seller by Postgres row-level security.

**Architecture:** Monorepo with a FastAPI backend (sync SQLAlchemy 2, Alembic, psycopg 3) on Postgres 17 + pgvector (Supabase in production), and a React/TypeScript SPA whose `/api/*` calls go through a Cloudflare Pages Function to the API on Azure Container Apps. A deterministic in-memory generator produces the ground-truth ledger. A seeder writes it to the database, and later plans' evals reuse the same generator.

**Tech Stack:** Python 3.12, uv, FastAPI, Pydantic v2 + pydantic-settings, SQLAlchemy 2, Alembic, psycopg 3, argon2-cffi, pytest, hypothesis, ruff, mypy; React 19, TypeScript, Vite, Tailwind, TanStack Query, React Router, Recharts, Vitest + Testing Library; Docker + Docker Compose (`pgvector/pgvector:pg17`); GitHub Actions; GitHub Container Registry; Azure Container Apps; Supabase; Cloudflare Pages.

**Spec:** `docs/superpowers/specs/2026-11-29-kita-design.md` (this plan covers its Phases 0 and 1, §12).

## Global Constraints

- Money is integer centavos (`int` in Python, `bigint` in Postgres), currency always PHP. No `float` in any money path. Percentages use `Decimal` with ROUND_HALF_UP to the centavo.
- Times are stored in UTC; business dates (`occurred_on`, `paid_on`, `posted_on`, `delivered_on`) are `date` values computed in `Asia/Manila`.
- All Kita tables live in Postgres schema **`kita`**, never `public` (Supabase exposes `public` through its Data API). Roles `anon` and `authenticated`, when they exist, get no privileges on `kita`.
- Every seller-owned table has `seller_id uuid not null`, RLS enabled **and forced**, with policy `seller_id = current_setting('kita.seller_id', true)::uuid`. App requests run as the NOLOGIN role `kita_app` via `SET LOCAL ROLE`.
- All API routes live under `/api/v1`. Errors are JSON `{"detail": "..."}`.
- Fee rates in the demo are illustrative and labeled as such (`illustrative = true` on the rule). They are not the platforms' current schedules.
- Withholding rule (RR 16-2023): rate `0.01` on base share `0.5` of gross remittance, `effective_from = 2024-01-11` (verified 2026-11-29; see Plan 4), with the source URL from the spec. In the demo, gross remittance per order = `sale + seller_voucher` (both signed; shipping excluded).
- No Byppo names, code or data anywhere. No real seller or buyer data.
- Model and AI code are out of scope for this plan (no `anthropic` dependency yet).
- **Owner's working preference:** while features are in progress, write code without running builds, tests or previews; the "Run" steps can be batched into one verification pass when the owner asks. Commit steps run only with the owner's go-ahead.

## Review Focus

1. **A month with no data** (an empty month, or a seller with nothing yet): Overview returns zeros and an empty owed list, not a 500 or NaN. Test added in Task 12.
2. **Peso strings in odd formats** (`"(1,234.00)"`, `"PHP 1,234"`, `" ₱ 12 "`, `"1.234,50"`): parsed correctly or rejected with a clear `ValueError`, never silently mis-scaled. Test added in Task 3.
3. **Another seller's id in a URL** (`/api/v1/orders/{id}` for an order that exists under a different seller): 404, same as a missing id, with no leak of existence. Test added in Task 13.
4. **Running the demo reset twice, or while a demo session is open**: no duplicate rows; the open session either keeps working or gets a clean 401, never a 500. Test added in Task 11.
5. **Manila day boundary**: an order placed at 2026-11-30 23:30 Asia/Manila (15:30 UTC) belongs to November, not December, in both the ledger dates and the Overview month. Tests added in Tasks 8 and 12.

---

## File structure

```
kita/
├── Makefile                      # dev, test, lint, db-up, migrate, seed targets
├── docker-compose.yml            # postgres (pgvector/pgvector:pg17) on 5433
├── backend/Dockerfile
├── .github/workflows/deploy.yml
├── README.md
├── docs/engineering-log.md
├── .github/workflows/ci.yml
├── .github/workflows/demo-reset.yml
├── backend/
│   ├── pyproject.toml
│   ├── alembic.ini
│   ├── migrations/env.py, versions/0001_tenancy.py, 0002_ledger.py, 0003_rules.py
│   ├── kita/
│   │   ├── config.py             # Settings
│   │   ├── db.py                 # engine, system_session, seller_session
│   │   ├── money.py              # parse_php, format_php, pct
│   │   ├── timeutil.py           # MANILA, manila_date
│   │   ├── rules_data.py         # RULES specs + rule_value() (no DB)
│   │   ├── models/base.py, tenancy.py, ledger.py, rules.py, enums.py
│   │   ├── auth/passwords.py, sessions.py, deps.py, routes.py
│   │   ├── api/app.py, schemas.py, overview.py, ledger.py
│   │   ├── domain/overview.py, ledger_queries.py
│   │   └── demo/types.py, profiles.py, catalog.py, orders.py, settlement.py,
│   │        anomalies.py, generate.py, seed.py, reset.py
│   └── tests/conftest.py, test_*.py
└── frontend/
    ├── package.json, vite.config.ts, tailwind.config.js, tsconfig*.json, index.html
    ├── functions/api/[[path]].ts # Pages Function proxy to the API
    └── src/main.tsx, App.tsx, api/client.ts, api/types.ts, lib/money.ts,
        auth/AuthProvider.tsx, layout/AppShell.tsx,
        pages/Login.tsx, Overview.tsx, Ledger.tsx,
        components/Waterfall.tsx, OrderDrawer.tsx, MonthPicker.tsx
```

---

### Task 1: Repo scaffold, local Postgres, health endpoint, CI

**Files:**
- Create: `kita/.gitignore`, `kita/Makefile`, `kita/docker-compose.yml`, `kita/backend/pyproject.toml`, `kita/backend/kita/__init__.py`, `kita/backend/kita/api/app.py`, `kita/backend/tests/test_health.py`, `kita/.github/workflows/ci.yml`, `kita/README.md` (one paragraph + "Run locally")
- Test: `kita/backend/tests/test_health.py`

**Interfaces:**
- Produces: `kita.api.app.create_app() -> FastAPI` and module-level `app = create_app()`; `GET /api/v1/health -> {"status": "ok"}`.

- [ ] **Step 1: `git init` in `kita/`, add `.gitignore` (Python, Node, `.env`, `dist`, `.venv`, `node_modules`).**
- [ ] **Step 2: Write `docker-compose.yml`**: service `db`, image `pgvector/pgvector:pg17`, user/password/db `kita`, host port `5433`, healthcheck `pg_isready -U kita`.
- [ ] **Step 3: Write `pyproject.toml`**: Python `>=3.12`; deps `fastapi`, `uvicorn[standard]`, `pydantic-settings`, `sqlalchemy>=2`, `alembic`, `psycopg[binary]>=3`, `argon2-cffi`; dev deps `pytest`, `httpx`, `hypothesis`, `ruff`, `mypy`. Ruff line length 100; pytest `testpaths = ["tests"]`.
- [ ] **Step 4: Write the failing test**

```python
from fastapi.testclient import TestClient
from kita.api.app import create_app

def test_health_ok():
    client = TestClient(create_app())
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}
```

- [ ] **Step 5: Run it**: `cd backend && uv run pytest tests/test_health.py -v`. Expected: FAIL (module not found).
- [ ] **Step 6: Implement `create_app()`** with an `APIRouter(prefix="/api/v1")` holding `/health`.
- [ ] **Step 7: Run it again.** Expected: PASS.
- [ ] **Step 8: Write `ci.yml`** following Sukat's layout: backend job with a `pgvector/pgvector:pg17` service on 5432 (env `KITA_DATABASE_URL=postgresql+psycopg://kita:kita@localhost:5432/kita`), steps `uv sync`, `uv run ruff check .`, `uv run mypy kita`, `uv run alembic upgrade head` (enabled from Task 4), `uv run pytest`. The frontend job is added in Task 14.
- [ ] **Step 9: Makefile targets**: `db-up` (compose up -d db), `migrate`, `test`, `lint`, `dev-api` (uvicorn `--reload` on 8000), `seed` (from Task 11).
- [ ] **Step 10: Commit**: `chore: scaffold Kita repo with health endpoint and CI`

---

### Task 2: Settings and database sessions

**Files:**
- Create: `backend/kita/config.py`, `backend/kita/db.py`, `backend/kita/timeutil.py`, `backend/tests/conftest.py`
- Test: `backend/tests/test_db.py`, `backend/tests/test_timeutil.py`

**Interfaces:**
- Produces:
  - `Settings` (pydantic-settings, env prefix `KITA_`): `database_url: str`, `secret_key: str`, `cookie_secure: bool = True`, `demo_seller_slug: str = "lakbay-bags"`, `demo_user_email: str = "demo@kita.local"`, `internal_secret: str = ""`. `get_settings() -> Settings` (cached).
  - `kita.db.engine` (psycopg 3, `connect_args={"prepare_threshold": None}` for Supabase's pooler), `SessionLocal`. All models set `__table_args__ = {"schema": "kita"}` via `Base.metadata = MetaData(schema="kita")`.
  - `system_session() -> Iterator[Session]`: a contextmanager with a plain transaction (no role switch), for auth lookups, migrations-adjacent work and seeding.
  - `seller_session(seller_id: UUID) -> Iterator[Session]`: a contextmanager that opens a transaction and runs `SET LOCAL ROLE kita_app` and `SELECT set_config('kita.seller_id', :sid, true)`; commits on success, rolls back on error.
  - `kita.timeutil.MANILA = ZoneInfo("Asia/Manila")`; `manila_date(ts: datetime) -> date` (requires an aware datetime; raises `ValueError` if naive).
  - Test fixtures in `conftest.py`: `db_url` (creates database `kita_test` once per run, runs `alembic upgrade head`), `system_db` (a `Session` in a transaction rolled back after each test), `make_seller(name: str) -> UUID` (inserts via system session).

- [ ] **Step 1: Write failing tests**

```python
def test_manila_date_crosses_utc_midnight():
    ts = datetime(2026, 11, 30, 15, 30, tzinfo=UTC)   # 23:30 in Manila
    assert manila_date(ts) == date(2026, 11, 30)
    assert manila_date(datetime(2026, 11, 30, 16, 30, tzinfo=UTC)) == date(2026, 12, 1)

def test_manila_date_rejects_naive():
    with pytest.raises(ValueError):
        manila_date(datetime(2026, 11, 30, 12, 0))

def test_seller_session_sets_role_and_seller(db_url, make_seller):
    sid = make_seller("A")
    with seller_session(sid) as s:
        assert s.execute(text("select current_user")).scalar() == "kita_app"
        assert s.execute(text("select current_setting('kita.seller_id')")).scalar() == str(sid)
```

- [ ] **Step 2: Run**: `uv run pytest tests/test_timeutil.py tests/test_db.py -v`. Expected: FAIL. The role test stays failing until Task 4 creates `kita_app`; mark it `@pytest.mark.needs_roles` and run it again at the end of Task 4.
- [ ] **Step 3: Implement** `config.py`, `timeutil.py`, `db.py`, `conftest.py` to the interfaces above.
- [ ] **Step 4: Run** the time tests. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: settings, seller-scoped DB sessions, Manila dates`

---

### Task 3: Money helpers

**Files:**
- Create: `backend/kita/money.py`
- Test: `backend/tests/test_money.py`

**Interfaces:**
- Produces:
  - `parse_php(text: str) -> int`: accepts an optional `₱`, `PHP` or `Php` prefix, spaces, thousands commas, an optional leading `-` or wrapping parentheses for negatives, 0–2 decimals. Returns centavos. Raises `ValueError(f"not a peso amount: {text!r}")` for anything else, including a comma decimal separator (`"1.234,50"`) and more than 2 decimals.
  - `format_php(centavos: int) -> str`: `"₱1,234.50"`, negatives `"-₱1,234.50"`, zero `"₱0.00"`.
  - `pct(amount_centavos: int, rate: Decimal) -> int`: `amount × rate` rounded half-up to the centavo, away from zero for negatives (`pct(-5, Decimal("0.1")) == -1`).

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.parametrize("text,expected", [
    ("₱1,234.50", 123450), ("1234.5", 123450), ("PHP 1,234", 123400), (" ₱ 12 ", 1200),
    ("-12.00", -1200), ("(1,234.00)", -123400), ("0", 0), ("Php 0.05", 5),
])
def test_parse_php_ok(text, expected):
    assert parse_php(text) == expected

@pytest.mark.parametrize("text", ["", "abc", "1.234,50", "12.345", "₱", "1,23", "--5", "(5"])
def test_parse_php_rejects(text):
    with pytest.raises(ValueError):
        parse_php(text)

def test_format_php():
    assert format_php(123450) == "₱1,234.50"
    assert format_php(-5) == "-₱0.05"
    assert format_php(0) == "₱0.00"

def test_pct_half_up():
    assert pct(1000, Decimal("0.0224")) == 22        # 22.4 → 22
    assert pct(125, Decimal("0.1")) == 13            # 12.5 → 13
    assert pct(-125, Decimal("0.1")) == -13

@given(st.integers(min_value=-10**12, max_value=10**12))
def test_format_parse_roundtrip(c):
    assert parse_php(format_php(c)) == c
```

- [ ] **Step 2: Run**: `uv run pytest tests/test_money.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** with one anchored regex for the accepted grammar and `Decimal.quantize(Decimal("1"), ROUND_HALF_UP)` for `pct`.
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: peso parsing, formatting and percentage rounding`

---

### Task 4: Tenancy schema, roles and RLS

**Files:**
- Create: `backend/alembic.ini`, `backend/migrations/env.py`, `backend/migrations/versions/0001_tenancy.py`, `backend/kita/models/base.py`, `backend/kita/models/enums.py`, `backend/kita/models/tenancy.py`
- Test: `backend/tests/test_tenancy_schema.py`

**Interfaces:**
- Produces:
  - `Base` (DeclarativeBase) with naming conventions; `UUIDPk` mixin (`id: Mapped[UUID]`, server default `gen_random_uuid()`); `Timestamps` mixin (`created_at timestamptz default now()`).
  - `Seller(id, slug unique, name, tin_registered bool default false, withholding_exempt bool default false, created_at)`: no RLS (looked up by auth).
  - `User(id, seller_id FK cascade, email unique (lower-cased), password_hash, is_demo bool, created_at)`: no RLS.
  - `AuthSession(token_hash bytea PK, user_id FK cascade, csrf_token text, expires_at timestamptz, created_at)`: no RLS.
  - Migration 0001 creates NOLOGIN roles `kita_app` and `kita_readonly` if missing (`DO $$ … IF NOT EXISTS (SELECT FROM pg_roles …)`), grants `kita_app` to the migrating user (`GRANT kita_app TO CURRENT_USER`), creates schema `kita`, sets `search_path` for the app roles to `kita, public`, grants `USAGE` on schema `kita` to both roles, revokes everything on `kita` from `anon` and `authenticated` if those roles exist (Supabase), and sets default privileges in `kita`: `kita_app` gets SELECT/INSERT/UPDATE/DELETE on tables, `kita_readonly` gets SELECT. Extensions: `pgcrypto`, `vector`.
  - Helper `migrations/rls.py`: `enable_seller_rls(table: str) -> None` (ENABLE + FORCE RLS, policy `seller_isolation` for ALL using and with check `seller_id = current_setting('kita.seller_id', true)::uuid`).

- [ ] **Step 1: Write failing tests**: `alembic upgrade head` creates the three tables in schema `kita` (and none in `public`), both roles exist, and the `vector` extension is installed (query `pg_extension`). `test_no_public_api_exposure`: create roles `anon` and `authenticated` in the test DB before migrating (as Supabase has them), then assert `has_schema_privilege('anon', 'kita', 'USAGE')` is false and `has_table_privilege('anon', 'kita.users', 'SELECT')` is false.
- [ ] **Step 2: Run**: `make db-up && uv run pytest tests/test_tenancy_schema.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the models, `env.py` (reads `get_settings().database_url`, `target_metadata = Base.metadata`), migration 0001 and `rls.py`.
- [ ] **Step 4: Run** the tenancy tests and the `needs_roles` test from Task 2. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: tenancy schema, app roles, RLS helper`

---

### Task 5: Ledger schema with RLS

**Files:**
- Create: `backend/migrations/versions/0002_ledger.py`, `backend/kita/models/ledger.py`
- Modify: `backend/kita/models/enums.py`
- Test: `backend/tests/test_ledger_schema.py`, `backend/tests/test_rls.py`

**Interfaces:**
- Produces (enums are `StrEnum`, stored as `text` with a CHECK constraint):
  - `ChannelKind`: `shopee, lazada, tiktok, shopify, paymongo, xendit, gcash, bank, xero`
  - `OrderStatus`: `in_transit, delivered, completed, returned, failed_delivery, cancelled`
  - `PaymentMethod`: `cod, ewallet, card`
  - `EventType`: `sale, seller_voucher, commission, transaction_fee, service_fee, shipping_fee_charged, shipping_subsidy, return_shipping, refund, withholding_tax, adjustment`
  - `PayoutDestination`: `bank, gcash`
  - Models (every one has `seller_id` and RLS via `enable_seller_rls`):
    - `Channel(id, seller_id, kind, display_name, status text default 'active', created_at)`
    - `Product(id, seller_id, name, sku_base)`
    - `Listing(id, seller_id, channel_id, external_id, title, sku, price_centavos)`; unique `(channel_id, external_id)`
    - `Order(id, seller_id, channel_id, external_id, placed_at timestamptz, placed_on date, delivered_on date null, completed_on date null, status, payment_method, gross_centavos, platform_voucher_centavos default 0)`; unique `(channel_id, external_id)`; index `(seller_id, placed_on)`
    - `OrderLine(id, seller_id, order_id cascade, listing_id, qty int check > 0, unit_price_centavos)`
    - `Payout(id, seller_id, channel_id, external_id, paid_on date, amount_centavos, destination, reference)`; unique `(channel_id, external_id)`
    - `MoneyEvent(id, seller_id, channel_id, order_id null, payout_id null, type, amount_centavos, occurred_on date, external_key text, meta jsonb default '{}')`; unique `(channel_id, external_key)`; indexes `(seller_id, occurred_on desc, id desc)`, `(payout_id)`, `(order_id)`
    - `BankTransaction(id, seller_id, account PayoutDestination, posted_on date, amount_centavos, description, reference null, external_key)`; unique `(seller_id, account, external_key)`
  - All FKs to `orders`, `payouts` and `channels` cascade on delete from `sellers`.

- [ ] **Step 1: Write the failing RLS test**

```python
def test_seller_cannot_see_or_write_other_sellers_rows(db_url, make_seller):
    a, b = make_seller("A"), make_seller("B")
    with seller_session(a) as s:
        ch = Channel(seller_id=a, kind=ChannelKind.shopee, display_name="Shopee")
        s.add(ch); s.flush()
        ch_id = ch.id
    with seller_session(b) as s:
        assert s.get(Channel, ch_id) is None
        assert s.scalar(select(func.count()).select_from(Channel)) == 0
        with pytest.raises(DBAPIError):           # WITH CHECK blocks cross-tenant insert
            s.add(Channel(seller_id=a, kind=ChannelKind.lazada, display_name="x")); s.flush()

def test_no_seller_setting_sees_nothing(db_url, make_seller):
    ...  # SET LOCAL ROLE kita_app without kita.seller_id → count is 0, no error
```

  Also `test_ledger_schema.py`: a duplicate `(channel_id, external_key)` money event raises `IntegrityError`; an invalid enum value raises `IntegrityError`.
- [ ] **Step 2: Run**: `uv run pytest tests/test_rls.py tests/test_ledger_schema.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** the models and migration 0002 (call `enable_seller_rls` for each table).
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: canonical ledger schema with forced RLS`

---

### Task 6: Rules (fees and withholding) as data

**Files:**
- Create: `backend/kita/rules_data.py`, `backend/kita/models/rules.py`, `backend/migrations/versions/0003_rules.py`
- Test: `backend/tests/test_rules.py`

**Interfaces:**
- Produces:
  - `RuleSpec` (frozen dataclass): `key: str, value: Decimal, effective_from: date, effective_to: date | None, source_url: str | None, note: str, illustrative: bool`.
  - `RULES: tuple[RuleSpec, ...]` with exactly these keys and values (all fee rows `illustrative=True`, `effective_from=2024-01-01`):

    | key | value |
    |---|---|
    | `fee.commission.shopee` | 0.08 |
    | `fee.transaction.shopee` | 0.0224 |
    | `fee.commission.lazada` | 0.07 |
    | `fee.transaction.lazada` | 0.0224 |
    | `fee.commission.tiktok` | 0.06 |
    | `fee.transaction.tiktok` | 0.03 |
    | `fee.processing_pct.paymongo.card` | 0.035 |
    | `fee.processing_fixed_centavos.paymongo.card` | 1500 |
    | `fee.processing_pct.paymongo.ewallet` | 0.025 |
    | `withholding.rr16_2023.rate` | 0.01 (illustrative=False, source = the spec's Baker McKenzie URL) |
    | `withholding.rr16_2023.base_share` | 0.5 (same source) |

  - `rule_value(key: str, on: date) -> Decimal`: picks the spec whose window contains `on`; raises `KeyError(key)` if none.
  - `Rule` model (global, **no** RLS; `kita_app` and `kita_readonly` get SELECT): columns mirror `RuleSpec` plus `id`; unique `(key, effective_from)`. Migration 0003 creates it and inserts `RULES`.

- [ ] **Step 1: Write failing tests**: `rule_value("fee.commission.shopee", date(2026, 5, 1)) == Decimal("0.08")`; `rule_value("withholding.rr16_2023.rate", date(2023, 12, 31))` raises `KeyError`; after migrations the `rules` table row count equals `len(RULES)`; every `withholding.*` row has a non-null `source_url`.
- [ ] **Step 2: Run**: `uv run pytest tests/test_rules.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** `rules_data.py`, the model and migration 0003.
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: versioned fee and withholding rules`

---

### Task 7: Auth (passwords, sessions, CSRF, demo login)

**Files:**
- Create: `backend/kita/auth/passwords.py`, `sessions.py`, `deps.py`, `routes.py`; `backend/kita/api/schemas.py`
- Modify: `backend/kita/api/app.py` (include the auth router)
- Test: `backend/tests/test_auth.py`

**Interfaces:**
- Consumes: `system_session`, `seller_session`, `User`, `AuthSession`, `Seller`, `Settings`.
- Produces:
  - `hash_password(pw: str) -> str`, `verify_password(hash: str, pw: str) -> bool` (argon2id).
  - `create_session(db: Session, user_id: UUID, ttl: timedelta) -> tuple[str, str]` returns `(raw_token, csrf_token)`; stores only `sha256(raw_token)`. `resolve_session(db, raw_token) -> User | None` (none if missing or expired). `delete_session(db, raw_token) -> None`.
  - Cookies: `kita_session` (HttpOnly, Secure per settings, SameSite=Lax, Path=/) and `kita_csrf` (not HttpOnly, same flags). TTL 14 days, demo 1 day.
  - Deps: `current_user() -> User` (401 `{"detail":"not signed in"}`); `require_csrf()` (on unsafe methods compares header `X-CSRF-Token` with the session's csrf token; 403 on mismatch); `seller_db(user=Depends(current_user)) -> Iterator[Session]` wraps `seller_session(user.seller_id)`.
  - Routes: `POST /api/v1/auth/login {email, password}` → 204 + cookies, 401 on bad credentials (same message for unknown email and wrong password); `POST /api/v1/auth/demo` → 204 + cookies for the user with `email == settings.demo_user_email`, 503 `{"detail":"demo not seeded"}` if absent; `POST /api/v1/auth/logout` (CSRF) → 204 and clears cookies; `GET /api/v1/auth/me` → `MeOut {user_id, email, is_demo, seller: {id, name, slug}}`.

- [ ] **Step 1: Write failing tests**: a login round trip sets both cookies and `/me` returns the seller; a wrong password and an unknown email both give 401 with identical bodies; an expired session (force `expires_at` into the past) gives 401 on `/me`; logout without the CSRF header gives 403, with it 204, and `/me` then gives 401; `/auth/demo` before seeding gives 503.
- [ ] **Step 2: Run**: `uv run pytest tests/test_auth.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: cookie sessions with CSRF and demo login`

---

### Task 8: Demo generator, part 1: types, channel profiles, catalog, orders

**Files:**
- Create: `backend/kita/demo/types.py`, `profiles.py`, `catalog.py`, `orders.py`
- Test: `backend/tests/demo/test_orders.py`

**Interfaces:**
- Produces:
  - `types.py` (frozen dataclasses; ids are `UUID` from `uuid5(NAMESPACE, f"{seed}:{kind}:{n}")` so runs are reproducible): `GChannel(id, kind, display_name)`, `GProduct(id, name, sku_base)`, `GListing(id, channel_id, product_id, external_id, title, sku, price_centavos)`, `GOrder(id, channel_id, external_id, placed_at, placed_on, delivered_on, completed_on, status, payment_method, gross_centavos, platform_voucher_centavos, seller_voucher_centavos)`, `GLine(id, order_id, listing_id, qty, unit_price_centavos)`, `GEvent(id, channel_id, order_id, payout_id, type, amount_centavos, occurred_on, external_key)`, `GPayout(id, channel_id, external_id, paid_on, amount_centavos, destination, reference)`, `GBankTxn(id, account, posted_on, amount_centavos, description, reference, external_key)`, `GAnomaly(kind: str, refs: dict[str, str])`.
  - `profiles.py`: `ChannelProfile(kind, display_name, share_of_orders, cod_share, return_rate, failed_delivery_rate, delivery_days: tuple[int, int], buyer_confirm_days: int, payout_weekday: int, destination, shipping_charge_centavos, shipping_subsidy_share)`. `PROFILES: tuple[ChannelProfile, ...]` for shopee (0.45 share, COD 0.35, payout Monday, bank), lazada (0.25, COD 0.30, Wednesday, bank), tiktok (0.20, COD 0.40, Friday, gcash), shopify (0.10, COD 0.0, card/ewallet via PayMongo, daily payouts T+2, bank). Return rates 0.03–0.06, failed delivery (COD only) 0.08.
  - `catalog.py`: `build_catalog(rng: random.Random, channels) -> tuple[list[GProduct], list[GListing]]`: 40 bag and accessory products; each listed on 2–4 channels with channel-specific retitling (word order, emoji, "COD ✓", Filipino words such as "bag na pang-araw-araw") and ±10% price variation. The ground truth `GListing.product_id` is kept for Plan 7's matcher eval.
  - `orders.py`: `generate_orders(rng, listings, profiles, start: date, end: date) -> tuple[list[GOrder], list[GLine]]`: ~25 orders per day on average; ×4 on 9.9, 10.10, 11.11 and 12.12; ×1.5 on the 15th and 30th; `placed_at` drawn in Manila time (08:00–24:00), converted to UTC; `placed_on = manila_date(placed_at)`; status by the profile's rates; orders whose `placed_on + delivery_days` falls after `end` are `in_transit`; seller voucher on 20% of orders (₱20–₱100), platform voucher on 25% of orders (₱10–₱150).

- [ ] **Step 1: Write failing tests**: the same seed gives identical orders (compare a SHA-256 of the sorted `external_id`s and amounts) and a different seed gives different ones; daily volume on 11.11 is at least 3× the median day; every order's `placed_on == manila_date(placed_at)`, with one forced order at 2026-11-30 15:30 UTC landing on 2026-11-30; every `GLine` references a listing on the same channel as its order; COD never appears on shopify; `failed_delivery` only occurs with COD.
- [ ] **Step 2: Run**: `uv run pytest tests/demo/test_orders.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: demo generator catalog and orders`

---

### Task 9: Demo generator, part 2: money events, payouts, withholding, deposits

**Files:**
- Create: `backend/kita/demo/settlement.py`
- Test: `backend/tests/demo/test_settlement.py`

**Interfaces:**
- Consumes: `GOrder`, `GLine`, `ChannelProfile`, `rule_value`, `pct`.
- Produces: `settle(rng, orders, lines, profiles, end: date, withholding_exempt: bool = False) -> tuple[list[GEvent], list[GPayout], list[GBankTxn]]` with these rules:
  - **Completed order** (on `completed_on = delivered_on + buyer_confirm_days`): `sale = +gross`, `seller_voucher = −seller_voucher_centavos` (if any), `commission = −pct(gross, fee.commission.<kind>)`, `transaction_fee = −pct(gross, fee.transaction.<kind>)` (shopify: the PayMongo card or ewallet fee instead, as `transaction_fee`), `shipping_fee_charged = −profile.shipping_charge_centavos`, `shipping_subsidy = +pct(shipping_charge, shipping_subsidy_share)`, `withholding_tax = −pct(pct(sale + seller_voucher, base_share), rate)` for marketplaces only (shopee, lazada, tiktok), unless `withholding_exempt`.
  - **Returned order**: the completed-order events, then on the return date `refund = −gross + seller_voucher_centavos` and `return_shipping = −profile.shipping_charge_centavos`; withholding is not reversed (Plan 5 tracks it).
  - **Failed delivery**: `return_shipping` only. **Cancelled, in transit**: no events.
  - `occurred_on` is the business date of each event; `external_key = f"{order.external_id}:{type}"` (or `:{type}:return` for return-side events).
  - **Payouts**: per channel, on each `payout_weekday` (shopify: daily, T+2), sum all unpaid events with `occurred_on` before the payout date; skip if the sum is ≤ 0; link those events to the payout. `amount_centavos` equals the sum exactly (anomalies come in Task 10).
  - **Deposits**: one `GBankTxn` per payout on `paid_on + 1` (bank) or `paid_on` (gcash), same amount, description like `"SHOPEE PH PAYOUT {reference}"`. Add ~2 unrelated debits a week (rent, courier top-ups) so matching isn't trivial.

- [ ] **Step 1: Write failing tests** (hypothesis over seeds 0–50 with a 60-day window to keep it fast):

```python
@given(st.integers(0, 50))
def test_payout_equals_sum_of_linked_events(seed):
    events, payouts, _ = settle_for_seed(seed)
    by_payout = defaultdict(int)
    for e in events:
        if e.payout_id: by_payout[e.payout_id] += e.amount_centavos
    assert all(by_payout[p.id] == p.amount_centavos for p in payouts)

def test_withholding_matches_rule_for_one_order():
    # gross 100000, seller voucher 5000 → base 95000 × 0.5 = 47500 × 0.01 = 475
    assert withholding_event(order_gross=100000, seller_voucher=5000).amount_centavos == -475

def test_shopify_has_no_withholding_or_commission(): ...
def test_returned_order_nets_to_minus_fees_and_shipping(): ...
def test_every_payout_has_one_matching_deposit(): ...
def test_external_keys_unique_per_channel(): ...
```

- [ ] **Step 2: Run**: `uv run pytest tests/demo/test_settlement.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: demo settlement with fees, withholding, payouts and deposits`

---

### Task 10: Demo generator, part 3: anomalies and `generate()`

**Files:**
- Create: `backend/kita/demo/anomalies.py`, `backend/kita/demo/generate.py`
- Test: `backend/tests/demo/test_generate.py`

**Interfaces:**
- Consumes: Tasks 8–9.
- Produces:
  - `inject_anomalies(rng, truth: GroundTruth) -> GroundTruth` (returns a new value) adding exactly one of each, recorded in `truth.anomalies` with refs:
    - `short_payout`: one Lazada payout's `amount_centavos` reduced by ₱1,204.00; refs `{payout_id}`
    - `double_shipping_fee`: a second `shipping_fee_charged` event (`external_key` suffix `:dup`) on one Shopee order, linked to that order's payout, with the payout amount raised to match so invariant 1 still holds; refs `{order_id, event_id}`
    - `stuck_cod`: a TikTok COD order `completed` 30+ days before `end` whose events stay unpaid; refs `{order_id}`
    - `return_without_refund`: a Shopee `returned` order with its `refund` event removed; refs `{order_id}`
    - `combined_deposit`: two consecutive Shopee payouts deposited as one bank transaction for their sum; refs `{payout_ids, bank_txn_id}`
  - `GroundTruth` (dataclass): `seller_name="Lakbay Bags"`, `slug="lakbay-bags"`, `channels, products, listings, orders, lines, events, payouts, bank_txns, anomalies`.
  - `generate(seed: int = 7, end: date = date(2026, 11, 28), months: int = 12) -> GroundTruth`.

- [ ] **Step 1: Write failing tests**: `generate(7)` is deterministic (hash of all records); it has exactly one anomaly of each of the five kinds; invariant 1 holds for every payout except the `short_payout` one, which is exactly 120400 short; the `stuck_cod` order has no linked payout; there's no `refund` event for the `return_without_refund` order; total orders are between 7,000 and 11,000.
- [ ] **Step 2: Run**: `uv run pytest tests/demo/test_generate.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: demo ground truth with injected anomalies`

---

### Task 11: Seeding and demo reset

**Files:**
- Create: `backend/kita/demo/seed.py`, `backend/kita/demo/reset.py`
- Modify: `kita/Makefile` (`seed: cd backend && uv run python -m kita.demo.reset`)
- Test: `backend/tests/demo/test_seed.py`

**Interfaces:**
- Consumes: `GroundTruth`, models, `system_session`, `seller_session`, `hash_password`.
- Produces:
  - `seed_demo(truth: GroundTruth, settings: Settings) -> UUID`: in one transaction, inserts the seller and the demo user (`is_demo=True`, random password hash, nobody knows it), then everything else with `seller_session` semantics, using bulk `insert()` in chunks of 5,000. Returns `seller_id`.
  - `reset_demo(seed: int = 7) -> UUID`: in one transaction, deletes the seller with `slug == truth.slug` (cascades), then `seed_demo`. Existing demo `AuthSession` rows are deleted with the user, so an open demo tab gets a clean 401 and can tap "Try the demo" again.
  - CLI `python -m kita.demo.reset [--seed N]` prints counts per table.

- [ ] **Step 1: Write failing tests**: after `reset_demo()`, row counts per table equal the ground truth's lengths; running `reset_demo()` twice leaves the same counts; a session created before the second reset gets 401 on `/auth/me` afterwards (not 500); `/auth/demo` then works; the sum of `money_events.amount_centavos` in the DB equals the sum in the ground truth.
- [ ] **Step 2: Run**: `uv run pytest tests/demo/test_seed.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again**, then `make seed` once against the dev DB. Expected: PASS; the CLI prints about 9k orders.
- [ ] **Step 5: Commit**: `feat: seed and reset the demo seller`

---

### Task 12: Overview (domain + API)

**Files:**
- Create: `backend/kita/domain/overview.py`, `backend/kita/api/overview.py`
- Modify: `backend/kita/api/schemas.py`, `backend/kita/api/app.py`
- Test: `backend/tests/test_overview.py`

**Interfaces:**
- Consumes: `seller_db`, `MoneyEvent`, `Payout`, `Channel`.
- Produces:
  - `month_overview(db: Session, month: date) -> OverviewOut` where `month` is the first day of the month. `OverviewOut` (Pydantic, all amounts `int` centavos): `month: str ("YYYY-MM"), gross_sales, seller_vouchers, commission, fees, shipping, refunds, withholding, other, net, received, owed_by_channel: list[ChannelAmount{channel_id, kind, display_name, amount}]`.
    - Buckets by `EventType` for events with `occurred_on` in the month: `gross_sales=sale`, `seller_vouchers=seller_voucher`, `commission=commission`, `fees=transaction_fee+service_fee`, `shipping=shipping_fee_charged+shipping_subsidy+return_shipping`, `refunds=refund`, `withholding=withholding_tax`, `other=adjustment`; `net` = the sum of all buckets.
    - `received` = Σ `payouts.amount_centavos` with `paid_on` in the month.
    - `owed_by_channel` = per channel, Σ events with `payout_id IS NULL` and `occurred_on <= month end`; only channels with a non-zero amount, sorted by amount descending.
  - `GET /api/v1/overview?month=YYYY-MM` (defaults to the current Manila month); 422 for a malformed month.

- [ ] **Step 1: Write failing tests**: on a hand-built fixture seller (3 orders, 1 payout), each bucket equals the hand-computed number and `net == sum of buckets`; an empty month returns all zeros and `owed_by_channel == []`; an event on 2026-11-30 counts in `2026-11` and not in `2026-12`; `month=2026-13` gives 422; seller B's request never includes seller A's events.
- [ ] **Step 2: Run**: `uv run pytest tests/test_overview.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement** with one grouped SQL query per figure (no Python loops over events).
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: monthly overview waterfall API`

---

### Task 13: Ledger API (events list and order detail)

**Files:**
- Create: `backend/kita/domain/ledger_queries.py`, `backend/kita/api/ledger.py`
- Modify: `backend/kita/api/schemas.py`, `backend/kita/api/app.py`
- Test: `backend/tests/test_ledger_api.py`

**Interfaces:**
- Produces:
  - `EventOut {id, occurred_on, channel_id, channel_kind, type, amount, order_id, order_external_id, payout_id}`; `EventPage {items: list[EventOut], next_cursor: str | None}`.
  - `list_events(db, *, channel_id: UUID | None, types: list[EventType], date_from: date | None, date_to: date | None, order_id: UUID | None, cursor: str | None, limit: int) -> EventPage`: keyset pagination ordered by `(occurred_on desc, id desc)`; the cursor is URL-safe base64 of `"{occurred_on}|{id}"`; a bad cursor raises `ValueError` → 400.
  - `GET /api/v1/ledger/events` with query params of the same names (`type` repeatable, `limit` 1–200, default 50).
  - `OrderDetailOut {id, external_id, channel_kind, placed_at, placed_on, delivered_on, completed_on, status, payment_method, gross, platform_voucher, lines: [{title, sku, qty, unit_price}], events: list[EventOut], payouts: [{id, external_id, paid_on, amount, destination}]}`.
  - `GET /api/v1/orders/{order_id}` → 404 `{"detail":"order not found"}` for a missing id **and** for another seller's id.
  - `GET /api/v1/channels` → `[{id, kind, display_name, status}]` (used by the filters).

- [ ] **Step 1: Write failing tests**: walking pages of size 7 over 30 events returns each event exactly once in order; a type filter and a date range combine with AND; a garbage cursor gives 400; an order id belonging to seller A requested by seller B gives 404 with a body identical to a random UUID's; the order detail's events sum to that order's net.
- [ ] **Step 2: Run**: `uv run pytest tests/test_ledger_api.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: ledger events and order detail API`

---

### Task 14: Frontend scaffold, auth and the same-origin proxy

**Files:**
- Create: `frontend/` via Vite's `react-ts` template, plus Tailwind; `frontend/functions/api/[[path]].ts`; `src/api/client.ts`, `src/api/types.ts`, `src/lib/money.ts`, `src/auth/AuthProvider.tsx`, `src/layout/AppShell.tsx`, `src/pages/Login.tsx`, `src/App.tsx`
- Modify: `.github/workflows/ci.yml` (add the frontend job: `npm ci`, `npm test`, `npx tsc -b`, `npm run build`)
- Test: `src/lib/money.test.ts`, `src/pages/Login.test.tsx`, `src/api/client.test.ts`

**Interfaces:**
- Consumes: the auth routes (Task 7).
- Produces:
  - `formatPhp(centavos: number): string`, the same output as the backend's `format_php` (shared test vectors).
  - `api<T>(path: string, init?: RequestInit): Promise<T>`: prefixes `/api/v1`, `credentials: "same-origin"`, sets `X-CSRF-Token` from the `kita_csrf` cookie on non-GET requests, returns `undefined` for 204, throws `ApiError {status, detail}` otherwise.
  - `AuthProvider` + `useAuth(): {me: MeOut | null, loading: boolean, signInDemo(): Promise<void>, signOut(): Promise<void>}`; any `ApiError` 401 from a query clears `me` and routes to `/login`.
  - Routes: `/login`, `/` (Overview), `/ledger`; `AppShell` has the nav tabs from spec §4.2, with only Overview and Ledger enabled (the rest shown disabled, labeled "soon").
  - Pages Function: forwards `/api/*` requests to `${env.API_ORIGIN}` with the method, headers (minus `host`), body and query, and returns the response unchanged, including `set-cookie`.
  - `vite.config.ts` dev proxy: `/api` → `http://localhost:8000`.
  - The Login page: the "Kita" wordmark, one line ("See where your online selling money went, across every channel."), a **Try the demo** button, and an email/password form.

- [ ] **Step 1: Write failing tests**: `formatPhp` vectors (`123450 → "₱1,234.50"`, `-5 → "-₱0.05"`, `0 → "₱0.00"`); `api()` sends `X-CSRF-Token` on POST and not on GET (mock `fetch`, set `document.cookie`); clicking **Try the demo** calls `POST /api/v1/auth/demo`, then navigates to `/`.
- [ ] **Step 2: Run**: `cd frontend && npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again**, plus `npx tsc -b`. Expected: PASS, no type errors.
- [ ] **Step 5: Commit**: `feat: frontend scaffold, demo sign-in, same-origin API proxy`

---

### Task 15: Overview page

**Files:**
- Create: `src/pages/Overview.tsx`, `src/components/Waterfall.tsx`, `src/components/MonthPicker.tsx`
- Test: `src/components/Waterfall.test.ts`, `src/pages/Overview.test.tsx`

**Interfaces:**
- Consumes: `GET /api/v1/overview`, `formatPhp`.
- Produces: `toWaterfallSteps(o: OverviewOut): {label: string, start: number, end: number, kind: "total" | "down" | "up"}[]` in this order: Gross sales (total), Seller vouchers, Commission, Fees, Shipping, Refunds & returns, Withholding tax, Other (omitted when 0), Net (total), with the running total carried from step to step.
  - Page: a month picker (defaults to the latest month with data, which is `2026-11` for the demo); the waterfall (a Recharts stacked bar with a transparent base; the axis in pesos via `formatPhp`); cards for Net, Received this month, Owed by channel (a list); and placeholders "Exceptions: Plan 3" and "2307s: Plan 5" rendered as muted "coming soon" cards.

- [ ] **Step 1: Write failing tests**: `toWaterfallSteps` on a fixture gives the final step's `end` equal to `net`, each "down" step has `end < start`, and Other is absent when 0; the Overview page renders `₱` totals from a mocked API response and shows an empty state ("No sales this month") when every bucket is 0.
- [ ] **Step 2: Run**: `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: overview page with money waterfall`

---

### Task 16: Ledger page and order drawer

**Files:**
- Create: `src/pages/Ledger.tsx`, `src/components/OrderDrawer.tsx`
- Test: `src/pages/Ledger.test.tsx`

**Interfaces:**
- Consumes: `GET /api/v1/ledger/events`, `GET /api/v1/orders/{id}`, `GET /api/v1/channels`.
- Produces: a table (date, channel, type, order, amount right-aligned, red for negatives); filters for channel, type (multi-select) and a date range, kept in the URL query string; "Load more" using `next_cursor` (`useInfiniteQuery`); clicking an order id opens `OrderDrawer` with the order's lines, events (with the net at the bottom) and payouts. Event type labels in plain English ("Commission", "Shipping fee charged", "Withholding tax (RR 16-2023)").

- [ ] **Step 1: Write failing tests**: filters update the URL and the request params; "Load more" appends the second page; the drawer shows the order's net as the sum of its events.
- [ ] **Step 2: Run**: `npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run again.** Expected: PASS.
- [ ] **Step 5: Commit**: `feat: ledger page with filters and order drawer`

---

### Task 17: Deploy configuration, nightly reset, README, engineering log

**Files:**
- Create: `backend/Dockerfile`, `.dockerignore`, `.github/workflows/deploy.yml`, `.github/workflows/demo-reset.yml`, `docs/deploy.md`, `docs/engineering-log.md`
- Modify: `README.md`

**Interfaces:**
- Produces:
  - `backend/Dockerfile`: `python:3.12-slim` base, uv installed from its official image, `uv sync --frozen --no-dev`, non-root user, `EXPOSE 8000`, `CMD uvicorn kita.api.app:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips="*"`.
  - `deploy.yml` (on push to `main` after CI passes, plus `workflow_dispatch`): build and push `ghcr.io/kdgbduyu28/kita-api:{sha}` (the package is public); run `alembic upgrade head` from the runner against secret `KITA_DATABASE_URL`; `azure/login` with OIDC (secrets `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`; no client secret); `az containerapp update --name kita-api --resource-group kita --image ghcr.io/kdgbduyu28/kita-api:{sha}`; then poll `GET {API_ORIGIN}/api/v1/health` for up to 2 minutes and fail if it never returns 200.
  - `demo-reset.yml`: cron `0 19 * * *` (03:00 Manila) and `workflow_dispatch`; runs `uv run python -m kita.demo.reset` with secret `KITA_DATABASE_URL`. This also stops Supabase's free project from pausing.
  - `docs/deploy.md`, the one-time setup the owner does (not automated), in order:
    1. Supabase: new free project (region Singapore); copy the **session pooler** connection string as `KITA_DATABASE_URL` (`postgresql+psycopg://…:5432/postgres`).
    2. Azure: resource group `kita` (Southeast Asia); a Container Apps environment on the consumption plan; container app `kita-api` with ingress external on port 8000, **min replicas 0, max 1**, CPU 0.25 / memory 0.5 Gi, env vars `KITA_DATABASE_URL`, `KITA_SECRET_KEY`, `KITA_COOKIE_SECURE=true` as secrets; a federated credential for the GitHub repo's `main` branch (OIDC); a **budget alert at US$1** on the subscription.
    3. Cloudflare Pages: project `kita-ph` (if taken, pick another and note it), root `frontend`, build `npm run build`, output `dist`, env `API_ORIGIN=https://kita-api.<env-hash>.southeastasia.azurecontainerapps.io`.
    4. GitHub secrets: `KITA_DATABASE_URL`, the three `AZURE_*` ids, `API_ORIGIN`.
  - README: what Kita is (two sentences), a screenshot placeholder, the architecture diagram from spec §5, "Run locally" (`make db-up migrate seed dev-api`, `npm run dev`), the data-is-synthetic notice, a link to `docs/deploy.md`, and a roadmap list of Plans 2–10.
  - Engineering log: a dated entry for Plan 1 covering what AI coding tools produced, what was checked and how (tests, RLS tests, manual review).

- [ ] **Step 1: Verify locally end to end**: `make db-up migrate seed`, `make dev-api`, `npm run dev`; open `http://localhost:5173`, tap **Try the demo**, and confirm the Overview for `2026-11` shows a waterfall ending at Net, and the Ledger pages and the drawer work. Expected: no console errors; `/api/v1/auth/me` returns Lakbay Bags.
- [ ] **Step 2: Verify the image**: `docker build -t kita-api backend && docker run --rm -e KITA_DATABASE_URL=… -e KITA_SECRET_KEY=dev -p 8000:8000 kita-api`, then `curl localhost:8000/api/v1/health`. Expected: `{"status":"ok"}`.
- [ ] **Step 3: Write the workflows and docs.**
- [ ] **Step 4: Commit**: `chore: Docker image, Azure deploy workflow, nightly demo reset, docs`
- [ ] **Step 5 (owner)**: do the `docs/deploy.md` setup, add the GitHub secrets, and push to `kdgbduyu28/Kita`. Hosting starts only after the owner says go; the first deploy then runs from `deploy.yml`.

---

## Later plans (written when the previous one lands, because they build on its interfaces)

| Plan | Spec phase | Scope |
|---|---|---|
| 2 | Imports + AI mapper | the `LLMProvider` layer (Ollama, Gemini, Claude) + router + Langfuse + eval harness with the per-model score table; report renderers in the generator (Shopee/Lazada/TikTok CSV/XLSX + layout variants), `imports` and `column_mappings` tables, deterministic importers, the mapper with schema-validated output, the review step, the mapper eval, the `llm_calls` log |
| 3 | Reconciliation + exceptions | the reconciliation engine (§8.1), payout anomaly detection, the `exceptions` table, payouts screen, exceptions queue UI, the explainer and its eval |
| 4 | Live connectors | the `jobs` table + worker loop, `sync_runs`, the connector interface, PayMongo, Xendit, Shopify dev store, sync health UI, `/internal/tick`, seller sign-up + Turnstile |
| 5 | Taxes | verify the RR 16-2023 dates and base, the withholding tracker, 2307 and bank/GCash PDF rendering in the generator, the extraction feature and its eval, the Taxes screen |
| 6 | Copilot + RAG | the corpus, `documents` and `chunks`, fastembed + hybrid search + reranker, the RAG eval, the hand-written agent with safe text-to-SQL, the MCP server, the feedback loop, "try it live" limits, the copilot eval |
| 7 | Product matching | `listing_product_matches`, candidates + LLM judge, the review UI, the eval |
| 8 | Forecast + capacity + share | forecast + backtest, capacity, `share_links`, the lender page, PDF, the lender API |
| 9 | Accounting | the Xero demo-company connector |
| 10 | Polish | README eval table, demo GIF, portfolio page and PDFs |
