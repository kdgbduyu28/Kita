# Deploying Kita

Kita runs at ₱0: Azure Container Apps (monthly free allowance) for the API, Supabase's free
Postgres, Cloudflare Pages for the web app, and GitHub Actions for CI, deploys and the nightly
demo reset. Everything below is one-time setup by the owner.

## 1. Supabase (database)

1. Create a free project, region **Southeast Asia (Singapore)**.
2. Settings → Database → Connection string → **Session pooler** (IPv4, port 5432). Use it as
   `KITA_DATABASE_URL`, with the driver prefix:
   `postgresql+psycopg://postgres.<ref>:<password>@aws-0-ap-southeast-1.pooler.supabase.com:5432/postgres`
3. Kita's tables live in schema `kita`, which Supabase's Data API doesn't expose. The first
   migration also revokes `anon` and `authenticated` from it. Don't add `kita` to the exposed
   schemas.

## 2. Azure (API)

1. Create a resource group `kita` in **Southeast Asia**.
2. Create a Container Apps environment (consumption plan) and a container app `kita-api`:
   - image: any placeholder for now (the deploy workflow replaces it)
   - ingress: external, target port **8000**
   - scale: **min replicas 0, max 1**; CPU 0.25, memory 0.5 Gi
   - secrets / env vars: `KITA_DATABASE_URL`, `KITA_SECRET_KEY` (a long random string),
     `KITA_COOKIE_SECURE=true`, `KITA_FERNET_KEY` (from
     `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`),
     `KITA_INTERNAL_SECRET`, `KITA_WORKER=inprocess`, and optionally `KITA_GEMINI_API_KEY`,
     `KITA_TURNSTILE_SECRET`, `KITA_WEBHOOK_URL` / `KITA_WEBHOOK_SECRET`
3. The image is on GitHub Container Registry and public, so no Azure registry is needed.
4. Create an app registration with a **federated credential** for this GitHub repo, branch
   `main` (OIDC), and give it the *Contributor* role on resource group `kita`.
5. Cost Management → Budgets → a budget of **US$1** with an email alert, so any charge is noticed
   at once.

## 3. Cloudflare Pages (web app)

- Project `kita-ph` (if the name is taken, pick another and note it in the README).
- Root `frontend`, build `npm run build`, output `dist`.
- Environment variable `API_ORIGIN=https://kita-api.<env-hash>.southeastasia.azurecontainerapps.io`.
- `functions/api/[[path]].ts` forwards `/api/*` to the API, so cookies stay first-party.

## 4. GitHub secrets

`KITA_DATABASE_URL`, `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `API_ORIGIN`,
`KITA_INTERNAL_SECRET` (for the **Sync tick** workflow).

Cloudflare Pages also takes `VITE_TURNSTILE_SITE_KEY` (build-time) if you turn on Turnstile.

Finally add the repository **variable** (Settings → Secrets and variables → Actions →
Variables) `KITA_DEPLOYED` = `true`. Until it's set, Deploy API, Nightly demo reset and Sync tick
skip instead of failing.

Then push to `main`. CI runs; when it passes, **Deploy API** builds the image, migrates Supabase
and rolls the container app. Run **Nightly demo reset** once by hand to seed the demo seller.
