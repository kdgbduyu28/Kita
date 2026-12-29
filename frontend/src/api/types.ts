// Mirrors backend/kita/api/schemas.py. Amounts are integer centavos.
export interface SellerOut { id: string; name: string; slug: string }
export interface MeOut { user_id: string; email: string; is_demo: boolean; seller: SellerOut }

export interface ChannelOut { id: string; kind: string; display_name: string; status: string }
export interface ChannelAmount { channel_id: string; kind: string; display_name: string; amount: number }

export interface OverviewOut {
  month: string;
  gross_sales: number;
  seller_vouchers: number;
  commission: number;
  fees: number;
  shipping: number;
  refunds: number;
  withholding: number;
  other: number;
  net: number;
  received: number;
  owed_by_channel: ChannelAmount[];
  latest_month_with_data: string | null;
  open_exceptions: number;
}

export interface EventOut {
  id: string;
  occurred_on: string;
  channel_id: string;
  channel_kind: string;
  type: string;
  amount: number;
  order_id: string | null;
  order_external_id: string | null;
  payout_id: string | null;
  /** The platform's own name for a line Kita has no category for. */
  detail?: string | null;
}
export interface EventPage { items: EventOut[]; next_cursor: string | null }

export interface OrderDetailOut {
  id: string;
  external_id: string;
  channel_kind: string;
  placed_at: string;
  placed_on: string;
  delivered_on: string | null;
  completed_on: string | null;
  status: string;
  payment_method: string;
  gross: number;
  platform_voucher: number;
  lines: { title: string; sku: string; qty: number; unit_price: number }[];
  events: EventOut[];
  payouts: { id: string; external_id: string; paid_on: string; amount: number; destination: string }[];
}

export interface ColumnMapping { field: string; source: string | null; negate: boolean; confidence: number }
export interface Mapping {
  columns: ColumnMapping[];
  date_format: string;
  header_row: number;
  method: "known" | "rules" | "llm";
  route: string | null;
}
export interface ImportOut {
  id: string;
  channel_id: string;
  filename: string;
  source: string;
  status: "needs_review" | "ready" | "imported" | "failed";
  mapping: Mapping | null;
  headers: string[];
  preview: string[][];
  low_confidence: string[];
  rows_total: number;
  rows_imported: number;
  rows_rejected: number;
  rejected: { row: number; order: string; reason: string }[];
  already_present: number | null;
  duplicate: boolean;
  error: string | null;
  created_at: string;
}
export interface EarlierImportOut {
  id: string;
  channel_id: string;
  filename: string;
  rows_total: number;
  created_at: string;
}
export interface RowIssue { row: number; order: string; reason: string }
export interface RepairOut {
  import_id: string;
  plan_id: string;
  applied: boolean;
  rows_total: number;
  rows_present: number;
  rows_missing: number;
  missing: { row: number; order: string; settled_on: string; amount: number }[];
  change: number;
  rows_conflicting: number;
  conflicts: RowIssue[];
  rows_left_out: number;
  left_out: RowIssue[];
}
export interface FieldInfo { field: string; help: string }
export interface SampleFile { name: string; channel_kind: string; description: string }

export interface ExceptionOut {
  id: string;
  kind: string;
  severity: "high" | "medium" | "low";
  status: "open" | "resolved" | "ignored";
  title: string;
  amount: number;
  channel_id: string | null;
  evidence: { payout_ids?: string[]; order_ids?: string[]; event_ids?: string[]; bank_txn_ids?: string[] };
  explanation: string | null;
  explanation_method: "template" | "llm" | null;
  explanation_route: string | null;
  detected_on: string;
  resolution_note: string | null;
}
export interface WeeklyOut {
  week_start: string;
  week_end: string;
  new_count: number;
  new_amount: number;
  settled_count: number;
  settled_amount: number;
  open_count: number;
  open_amount: number;
  open_by_kind: { kind: string; label: string; count: number; amount: number }[];
  top_open: { id: string; kind: string; title: string; amount: number; since: string }[];
  missing_2307s: { channel: string; period: string; withheld: number; days_since_quarter_end: number }[];
  text: string;
}
export interface DepositOut { id: string; posted_on: string; amount: number; method: string; description: string }
export interface PayoutRowOut {
  id: string;
  channel_id: string;
  channel_name: string;
  external_id: string;
  paid_on: string;
  amount: number;
  events_total: number;
  gap: number;
  deposit: DepositOut | null;
  issues: string[];
}
export interface PayoutDetailOut extends PayoutRowOut {
  breakdown: Record<string, number>;
  orders: { id: string; external_id: string; net: number }[];
}

export interface TaxRowOut {
  channel_id: string;
  channel_name: string;
  period: string;
  ledger_withheld: number;
  expected_withheld: number;
  certificate_id: string | null;
  certificate_withheld: number | null;
  status: "ok" | "missing" | "mismatch" | "pending" | "no_withholding";
}
export interface CertificateOut {
  id: string;
  channel_id: string | null;
  period: string | null;
  payor_name: string | null;
  payor_tin: string | null;
  payee_tin: string | null;
  atc: string | null;
  income_payment: number | null;
  tax_withheld: number | null;
  filename: string;
  method: "llm" | "sample" | "manual";
  route: string | null;
  status: "needs_review" | "confirmed";
  extraction: { needs_review?: string[]; notes?: string[]; confidence?: Record<string, number> };
}

export interface ProposalOut {
  id: string;
  message_id: string;
  kind: "resolve_exception" | "decide_match" | "create_share_link" | "rerun_reconciliation";
  summary: string;
  reason: string | null;
  status: "pending" | "approved" | "rejected" | "expired" | "failed";
  result: Record<string, unknown> | null;
  expires_at: string;
  share_url: string | null;
}

export interface AnswerOut {
  message_id: string;
  text: string;
  citations: { ref: string; label: string }[];
  unsupported_amounts: string[];
  route: string | null;
  steps: { tool: string; args: Record<string, unknown>; ok: boolean; preview: string }[];
  cached: boolean;
  proposals: ProposalOut[];
}

export interface ForecastWeek { week_start: string; p10: number; p50: number; p90: number }
export interface ForecastOut {
  total: ForecastWeek[];
  channels: { channel_id: string | null; channel_name: string; model: string; mape: number | null; weeks: ForecastWeek[] }[];
  precomputed: boolean;
}
export interface CapacityOut {
  months: [string, number][];
  verified_monthly_cash: number;
  stability: number;
  reliability: number;
  capacity: number;
  lines: { label: string; value: string; explanation: string }[];
  enough_history: boolean;
  disclaimer: string;
}
export interface ShareOut {
  id: string;
  label: string;
  months: number;
  include_forecast: boolean;
  expires_at: string;
  revoked: boolean;
  views: number;
  last_viewed_at: string | null;
  url: string | null;
}
export interface LenderReport {
  seller_name: string;
  generated_at: string;
  expires_at: string;
  as_of: string;
  data_sources: { channel: string; kind: string; last_activity: string | null }[];
  verified_months: [string, number][];
  payout_reliability: number;
  returns_rate: number;
  open_payout_problems: number;
  capacity: CapacityOut;
  forecast_13_weeks: { p10: number; p50: number; p90: number } | null;
  notes: string[];
}

export interface MatchOut {
  id: string;
  listing_id: string;
  listing_title: string;
  listing_sku: string;
  channel: string;
  product_id: string | null;
  product_name: string | null;
  confidence: number;
  method: string;
  route: string | null;
  status: string;
  reason: string | null;
  candidates: { product_id: string; name: string; score: number }[];
}
export interface ProductOut {
  id: string;
  name: string;
  sku_base: string;
  listings: number;
  units_by_channel: Record<string, number>;
  sales_by_channel: Record<string, number>;
}

export interface TikTokStatus {
  available: boolean;
  connected: boolean;
  needs_reconnect: boolean;
  channel_id: string | null;
  last_synced_at: string | null;
  last_error: string | null;
}

export interface ChannelHealth {
  id: string;
  kind: string;
  display_name: string;
  connected: boolean;
  last_synced_at: string | null;
  last_error: string | null;
  runs: { started_at: string; status: string; pages: number; fetched: number; created: number; duplicates: number; retries: number; error: string | null }[];
}
