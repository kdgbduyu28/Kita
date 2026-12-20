# Pulling payouts straight from Shopee, Lazada and TikTok Shop

Checked 2026-12-20 on the platforms' own pages. Today Kita reads the reports a seller downloads.

| | Who can get access | Finance data | Main obstacle |
|---|---|---|---|
| **TikTok Shop** | A seller developer can make a **custom app for their own shop**, usually without app review, after developer onboarding | A Finance scope covers statements, payments and per-order settlement (from search results, not read on the page itself) | Philippine-specific rules not confirmed. A custom app needs review if TikTok classes it as a Connector, at 25 shops, or on request. A public app needs full review |
| **Lazada** | A "Self-Developed" account can connect its own or designated stores (up to 60, whitelisted). Serving any seller needs a commercial developer account, and after release sellers subscribe through the Service Market | `GetPayoutStatus`, `queryTransactionDetails`, `QueryAccountTransactions` | What documents each account type needs is only visible after signing up |
| **Shopee PH** | The **seller** must be Mall, a managed seller, or have 600+ completed orders in the last 30 days. About 3 working days to approve | Not confirmed: the API docs need an approved account | Most small sellers do not qualify. The page is from May 2021, so confirm it is still current |

## Recommendation

1. Keep report import as the main path. It works for every seller on every platform, and Shopee's
   rule shuts out the small sellers Kita is for.
2. If a real seller signs up, start with **TikTok Shop**: one custom app for one shop is the
   lightest approval, and it tests the idea.
3. Lazada next, if that works. Shopee only for a seller who already meets its rule.

`kita/connectors/` already has the shape for this (`paymongo.py`, `xendit.py`, `shopify.py`): each
platform would be one more connector. Nothing is built, because none can be tested without an
approved developer account and a real shop.

## Sources

- Shopee: <https://seller.shopee.ph/edu/article/7510>
- Lazada finance API (updated Jul 2024): <https://open.lazada.com/apps/doc/doc?nodeId=10705&docId=108249>
- Lazada seller authorization (updated Mar 2026): <https://open.lazada.com/apps/doc/doc?nodeId=10777&docId=108260>
- TikTok Shop app types: <https://partner.tiktokshop.com/docv2/page/create-your-app>
- TikTok Shop review process: <https://partner.tiktokshop.com/docv2/page/app-review-process>
- TikTok Shop scopes (seen only in search results): <https://partner.tiktokshop.com/docv2/page/access-scope>
