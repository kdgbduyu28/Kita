# Kita Plan 6: Cash forecast, borrowing capacity, lender share link + API, BigQuery export

**Goal:** The seller sees a 13-week cash-in forecast by channel with a range, and a borrowing
capacity whose formula is shown line by line. They can share a read-only lender report by link
(with an expiry, view log and revoke), which is also available as JSON and PDF. The reconciled
ledger can be exported to a BigQuery sandbox for analysts.

## Decisions
- **Forecast engine:** `statsforecast` AutoETS on weekly payout totals per channel, backtested by
  rolling origin against a seasonal-naive baseline (MAPE reported). statsforecast pulls numba,
  too heavy for a 0.5 GiB container, so it's an optional `forecast` dependency group: the nightly
  job (and `make forecast` locally) computes forecasts into `kita.forecasts`; the API serves the
  stored ones and falls back to an on-the-fly seasonal-naive baseline, labeled as such, when none
  exist. Week 1 also adds cash already earned but not paid out.
- **Capacity:** `verified_monthly_cash` = median of the last 6 full months of bank/GCash deposits
  matched to payouts; `stability` = clamp(1 − CV, 0.5, 1); `reliability` = share of those months'
  payouts with no open payout problem; `capacity = verified × 0.30 × stability × reliability × 6`.
  Constants are rules (`capacity.*`, illustrative) and the UI labels it "illustrative, not a credit
  decision".
- **Share links:** random token, SHA-256 stored, expiry required (7, 30 or 90 days), revocable,
  every view logged with a hashed IP. Lender report has no buyer data and no product detail.
- **BigQuery:** `python -m kita.integrations.bigquery_export` (optional `bigquery` group) loads
  `payouts`, `money_events` (with match status) and `orders` for one seller into a dataset.

## Tasks
1. Migration 0008: `forecasts` (seller RLS: channel_id null = all, week_start, p10, p50, p90,
   model, mape, computed_at), `share_links` (RLS not forced; token lookup), `share_views`,
   capacity rules.
2. `kita/domain/forecast.py`: `weekly_series(db)`, `baseline_forecast(series, h)`,
   `statsforecast_forecast(series, h)` (lazy import), `backtest(series, fn)`, `store_forecasts`,
   `get_forecast(db) -> ForecastOut`. `python -m kita.domain.forecast` for the nightly job.
3. `kita/domain/capacity.py`: `borrowing_capacity(db, as_of) -> CapacityOut` with each line.
4. `kita/api/lender.py`: seller side `GET /forecast`, `GET /capacity`, `POST/GET /share-links`,
   `POST /share-links/{id}/revoke`; public `GET /lender/reports/{token}` (JSON) and
   `GET /lender/reports/{token}/pdf`.
5. Frontend: `pages/Forecast.tsx`, `pages/Share.tsx`, public `pages/LenderReport.tsx` at `/r/:token`.
6. `kita/integrations/bigquery_export.py` and docs.
7. Tests: capacity edge cases (no history, one month, a spike month, every payout flagged),
   baseline forecast shape, share link expiry/revoke/view log, lender report has no buyer fields.
