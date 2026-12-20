# n8n: email me when Kita finds a payout problem

`payout-discrepancy.json` is an n8n workflow you can import (Workflows → Import from file):

1. **Webhook** receives Kita's `exceptions.created` event, and `summary.weekly` every Monday
   (found, settled and still-open problems in pesos, and the BIR 2307s to ask for).
2. **Verify signature** (Code node) recomputes `X-Kita-Signature` (HMAC-SHA256 of the body with
   your shared secret) and drops anything that doesn't match.
3. **High severity only** keeps `severity = high` items (short payouts, missing deposits,
   duplicate fees).
4. **Email** sends one message per problem with its title and Kita's explanation, and one for
   the weekly summary.

In Kita, set:

```bash
KITA_WEBHOOK_URL=https://<your-n8n>/webhook/kita-exceptions
KITA_WEBHOOK_SECRET=<a long random string, also set as KITA_WEBHOOK_SECRET in n8n>
```

Self-hosted n8n is free (`docker run -p 5678:5678 n8nio/n8n`).
