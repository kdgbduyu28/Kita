# Deploying Kita

Kita runs at ₱0: Render's free web service for the API, Supabase's free Postgres, Cloudflare Pages for the web app, and GitHub Actions for CI, deploys and the nightly
demo reset. Everything below is one-time setup by the owner.

## 1. Supabase (database)

1. Create a free project, region **Southeast Asia (Singapore)**.
2. Settings → Database → Connection string → **Session pooler** (IPv4, port 5432). Use it as
   `KITA_DATABASE_URL`, with the driver prefix:
   `postgresql+psycopg://postgres.<ref>:<password>@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres`
3. Kita's tables live in schema `kita`, which Supabase's Data API doesn't expose. The first
   migration also revokes `anon` and `authenticated` from it. Don't add `kita` to the exposed
   schemas.

## 2. Render (API)

1. Render → **New** → **Blueprint** → pick this repo. It reads `render.yaml` and creates the
   free web service `kita-api` in Singapore, built from `backend/Dockerfile`.
2. Fill in the values it asks for: `KITA_DATABASE_URL` (the same string as above),
   `KITA_INTERNAL_SECRET` (any long random string; the same goes in GitHub), `KITA_FERNET_KEY`
   (from `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`)
   and optionally `KITA_GEMINI_API_KEY`. `KITA_SECRET_KEY` is generated for you.
3. Auto-deploy is off: GitHub Actions migrates the database first and then calls Render.
   Settings → **Deploy Hook** → copy the URL for the `RENDER_DEPLOY_HOOK` secret.
4. Note the service URL (`https://kita-api-xxxx.onrender.com`) for `API_ORIGIN`.

The free service sleeps after 15 idle minutes; the first request after that takes about a
minute. Free instance hours are shared by every free service in the workspace (750 a month),
and a sleeping service uses none.

To connect a TikTok Shop, also add the three `KITA_TIKTOK_*` values described in
[marketplace-apis.md](marketplace-apis.md#setting-it-up-owner). Without them the feature is hidden.

## 3. Cloudflare Pages (web app)

- Direct upload, like the other projects: `cd frontend && npm run build && npx wrangler pages deploy --branch main`.
  `frontend/wrangler.toml` names the project (`kita-ph`, served at kita-ph-aa0.pages.dev) and sets
  `API_ORIGIN` to the Render URL.
- `functions/api/[[path]].ts` forwards `/api/*` to the API, so cookies stay first-party.

## 4. GitHub secrets

`KITA_DATABASE_URL`, `RENDER_DEPLOY_HOOK`, `API_ORIGIN` (the Render URL) and
`KITA_INTERNAL_SECRET` (for the **Sync tick** workflow, which wakes the API through the web app and waits out Render's 429 and 502 replies first; if the web address changes, change `WEB_ORIGIN` in `tick.yml` too).

Cloudflare Pages also takes `VITE_TURNSTILE_SITE_KEY` (build-time) if you turn on Turnstile.

Finally add the repository **variable** (Settings → Secrets and variables → Actions →
Variables) `KITA_DEPLOYED` = `true`. Until it's set, Deploy API, Nightly demo reset and Sync tick
skip instead of failing.

Then push to `main`. CI runs; when it passes, **Deploy API** migrates Supabase, calls Render's
deploy hook and waits until the health check reports the new commit. Run **Nightly demo reset** once by hand to seed the demo seller.
