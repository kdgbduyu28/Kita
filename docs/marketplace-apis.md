# Pulling payouts straight from Shopee, Lazada and TikTok Shop

Checked 2026-12-20 on the platforms' own pages, and TikTok Shop again on 2026-12-25. Kita reads the
reports a seller downloads. A TikTok Shop connector is built but has never met the real API; it
stays hidden until an app is configured ([below](#tiktok-shop-connector)).

| | Who can get access | Finance data | Main obstacle |
|---|---|---|---|
| **TikTok Shop** | A seller developer can make a **custom app for their own shop**. A Philippine local seller with one seller record goes through a standard review of the business documents; other sellers need an account manager or an invitation | Finance Information (`seller.finance.info`): statements, their transactions with a fee breakdown, and payments | The app must be approved before a real shop can authorize it, and may need review if TikTok classes it as a Connector or asks for one |
| **Lazada** | A "Self-Developed" account can connect its own or designated stores (up to 60, whitelisted). Serving any seller needs a commercial developer account, and after release sellers subscribe through the Service Market | `GetPayoutStatus`, `queryTransactionDetails`, `QueryAccountTransactions` | What documents each account type needs is only visible after signing up |
| **Shopee PH** | The **seller** must be Mall, a managed seller, or have 600+ completed orders in the last 30 days. About 3 working days to approve | Not confirmed: the API docs need an approved account | Most small sellers do not qualify. The page is from May 2021, so confirm it is still current |

## Recommendation

1. Keep report import as the main path. It works for every seller on every platform, and Shopee's
   rule shuts out the small sellers Kita is for.
2. If a real seller signs up, start with **TikTok Shop**: one custom app for one shop is the
   lightest approval, and the connector below is ready to try.
3. Lazada next, if that works. Shopee only for a seller who already meets its rule.

`kita/connectors/` already has the shape for this (`paymongo.py`, `xendit.py`, `shopify.py`): each
platform is one more connector. TikTok Shop is built (`tiktok*.py`); Lazada and Shopee are not.

## TikTok Shop connector

### What it does

1. **Authorize.** The seller opens TikTok's authorization page from Channels. The state Kita sends
   is signed, tied to the seller and to a cookie, expires in 30 minutes and works once. Kita accepts
   one Philippine shop with the finance scope, and stores the tokens encrypted (Fernet), like the
   other connectors.
2. **Renew.** Access tokens last 7 days. In the last day, or when TikTok refuses one, Kita renews it
   in a separate transaction that holds the channel's row lock. A second sync waits and then uses
   the new pair, and the new refresh token is saved before anything depends on it.
3. **Sync**, every 6 hours or on "Sync now": statements → each one's transactions → payments. The
   first sync reads 90 days; later ones start 3 days before the last finished one, or at the oldest
   statement not paid yet (up to 30 days). The position is saved, so an interrupted sync resumes.
4. **Book.** Amounts are decimal strings turned into whole centavos. Each transaction becomes one
   event per ledger type. A line Kita doesn't know becomes its own Adjustment showing TikTok's name
   for it, and any difference from TikTok's net is an Adjustment too, so every order adds up to
   TikTok's own figure. A paid payment becomes a payout linked to its statements' events.

### Reports and the live sync together

Both use the shop's one TikTok channel. A report row and an API transaction are the same settlement
when they name the same order (or adjustment) number and either their nets are equal, or both are
the sale (or both a later change) and their dates are at most 3 days apart.

- **Same net:** the report's events stay as the seller confirmed them, and gain the payout.
- **Different net:** TikTok's figures replace the report's.
- **No match** (a refund the report didn't include): added.
- **A report uploaded after connecting:** rows the sync already has are skipped; older ones are added.

A report that combines several settlements of one order, weeks apart, into a single row can't be
matched reliably.

### Setting it up (owner)

1. Sign in at <https://partner.tiktokshop.com> with the seller account and register as a
   **TikTok Shop Seller** developer. The shop must have passed identity or business verification.
2. **App & Service → Create app & service → Custom**, market Philippines, seller type Local, **Enable
   API** on. Redirect URL: `https://<web app>/api/v1/tiktok/callback`.
3. Under **Manage API**, enable only **Finance Information**.
4. In Render → `kita-api` → Environment, set `KITA_TIKTOK_APP_KEY`, `KITA_TIKTOK_APP_SECRET` and
   `KITA_TIKTOK_SERVICE_ID` from the app's page. `KITA_FERNET_KEY` must already be set. If the app
   has an IP allow list, Render's outbound addresses must be on it.
5. In Kita → Channels, press **Connect TikTok Shop** and compare the first statements with Seller
   Center before relying on them.

A seller-developer app can only be authorized by its owner's shop. The button appears for every
signed-up seller on that server (never the demo), but other shops will be refused by TikTok.
Disconnecting forgets the tokens and keeps the ledger. To withdraw the app's access as well, remove
it in Seller Center.

### UNVERIFIED

None of this has run against TikTok. The code's assumptions are in one marked block in
`backend/kita/connectors/tiktok.py`, plus the refresh errors in `tiktok_auth.py`.

| Question | What the code assumes |
|---|---|
| **How RR 16-2023 withholding appears.** No documented field covers the Philippines | A tax line named "withheld" or "withholding" is withholding tax. Any other tax line shows as an Adjustment, and the Taxes page would then show too little withheld |
| Signs. The docs call totals the sum of their lines, but the samples disagree | Lines arrive signed, charges negative |
| Which day a settlement belongs to | The UTC day before the statement was generated |
| `PAID` or `SETTLED`. The docs describe both for finished statements | Only `PAID` is final. If Philippine shops stop at `SETTLED`, no payouts appear |
| A statement's `payment_id` is the `id` in Get Payments | Yes |
| Error for a dead refresh token (no code documented), and whether an old one survives a lost reply | Any lasting refusal means "reconnect needed" |
| `state` on the seller authorization link: described on the page, absent from its example link | Accepted and returned |
| Whether Kita counts as a **Connector** app that needs review | Not known; ask Partner Center |

The first payment after connecting may include statements older than 90 days, so it can be reported
once as a payout that doesn't add up.

## Sources

- Shopee: <https://seller.shopee.ph/edu/article/7510>
- Lazada finance API (updated Jul 2024): <https://open.lazada.com/apps/doc/doc?nodeId=10705&docId=108249>
- Lazada seller authorization (updated Mar 2026): <https://open.lazada.com/apps/doc/doc?nodeId=10777&docId=108260>
- TikTok Shop app types: <https://partner.tiktokshop.com/docv2/page/create-your-app>
- TikTok Shop review process: <https://partner.tiktokshop.com/docv2/page/app-review-process>
- TikTok Shop scopes: <https://partner.tiktokshop.com/docv2/page/access-scope>
- TikTok Shop seller developer eligibility: <https://partner.tiktokshop.com/docv2/page/seller-developer-onboarding-onepager>
- One shop per seller-developer app: <https://partner.tiktokshop.com/docv2/page/guwthhrw>
- Signing (the worked example is a test): <https://partner.tiktokshop.com/docv2/page/sign-your-api-request>
- Authorization and tokens: <https://partner.tiktokshop.com/docv2/page/authorization-overview-202407>
- Authorized shops: <https://partner.tiktokshop.com/docv2/page/get-authorized-shops-202309>
- Finance overview: <https://partner.tiktokshop.com/docv2/page/finance-api-overview>
- Statements: <https://partner.tiktokshop.com/docv2/page/get-statements-202309>
- Transactions by statement: <https://partner.tiktokshop.com/docv2/page/get-transactions-by-statement-202501>
- Payments (202309 ended 2026-08-15): <https://partner.tiktokshop.com/docv2/page/get-payments-202605>
- Errors and rate limits: <https://partner.tiktokshop.com/docv2/page/common-errors>,
  <https://partner.tiktokshop.com/docv2/page/rate-limits>
