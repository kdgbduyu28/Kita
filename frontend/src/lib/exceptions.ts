export const KIND_LABELS: Record<string, string> = {
  payout_mismatch: "Payout doesn't add up",
  missing_deposit: "Deposit missing",
  combined_deposit: "Two payouts, one deposit",
  stuck_cod: "COD remittance stuck",
  return_without_refund: "Return with no refund",
  duplicate_fee: "Fee charged twice",
  unusual_payout: "Unusual payout",
  missing_2307: "BIR 2307 missing",
  "2307_mismatch": "BIR 2307 doesn't match",
};

export const SEVERITY_STYLE: Record<string, string> = {
  high: "bg-red-100 text-red-800",
  medium: "bg-amber-100 text-amber-800",
  low: "bg-stone-100 text-stone-700",
};
