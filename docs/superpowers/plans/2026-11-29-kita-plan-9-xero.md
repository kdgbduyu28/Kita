# Kita Plan 9: Xero (accounting) connector

**Goal:** A seller connects a Xero organisation (the free demo company works) with OAuth 2.0,
then (1) pushes a monthly summary journal of their marketplace money as a **draft** manual
journal, which they review and post in Xero, and (2) pulls Xero bank transactions into Kita so
payouts can be matched to deposits without uploading statements.

**Status:** written against Xero's public API docs (OAuth 2.0 code flow, `connections`,
`ManualJournals`, `BankTransactions`); unverified until the owner creates a Xero developer app.
Scopes are configurable (`KITA_XERO_SCOPES`) because Xero has been moving new apps to granular
scopes.

## Decisions
- Journal per month: credit Sales (gross), debit Discounts (seller vouchers), Marketplace fees
  (commission + transaction + service), Shipping (net), Refunds, Withholding tax receivable,
  and Marketplace clearing for the net; lines always balance to zero (tested). Account codes
  default to Xero's demo chart and are stored per connection.
- Sent with `Status: DRAFT` so nothing lands in the books without the seller's review.
- OAuth `state` is an HMAC of the seller id and a nonce, checked on the callback; tokens are
  Fernet-encrypted in the channel's credentials and refreshed when within 2 minutes of expiry.
