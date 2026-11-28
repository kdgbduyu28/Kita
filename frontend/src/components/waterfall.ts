import type { OverviewOut } from "../api/types";

export interface WaterfallStep {
  label: string;
  start: number;
  end: number;
  kind: "total" | "down" | "up";
}

const DEDUCTIONS: [keyof OverviewOut, string][] = [
  ["seller_vouchers", "Seller vouchers"],
  ["commission", "Commission"],
  ["fees", "Fees"],
  ["shipping", "Shipping"],
  ["refunds", "Refunds & returns"],
  ["withholding", "Withholding tax"],
  ["other", "Other"],
];

/** Gross sales down to net, carrying the running total from step to step. */
export function toWaterfallSteps(o: OverviewOut): WaterfallStep[] {
  const steps: WaterfallStep[] = [{ label: "Gross sales", start: 0, end: o.gross_sales, kind: "total" }];
  let running = o.gross_sales;
  for (const [key, label] of DEDUCTIONS) {
    const amount = o[key] as number;
    if (key === "other" && amount === 0) continue;
    steps.push({ label, start: running, end: running + amount, kind: amount < 0 ? "down" : "up" });
    running += amount;
  }
  steps.push({ label: "Net", start: 0, end: running, kind: "total" });
  return steps;
}
