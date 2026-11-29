import { describe, expect, it } from "vitest";
import type { OverviewOut } from "../api/types";
import { toWaterfallSteps } from "./waterfallSteps";

const base: OverviewOut = {
  month: "2026-11",
  gross_sales: 200_000,
  seller_vouchers: -5_000,
  commission: -4_000,
  fees: -1_120,
  shipping: -9_500,
  refunds: 0,
  withholding: -475,
  other: 0,
  net: 179_905,
  received: 139_405,
  owed_by_channel: [],
  latest_month_with_data: "2026-11",
  open_exceptions: 0,
};

describe("toWaterfallSteps", () => {
  it("ends at net and moves down for deductions", () => {
    const steps = toWaterfallSteps(base);
    expect(steps.at(-1)).toEqual({ label: "Net", start: 0, end: 179_905, kind: "total" });
    for (const s of steps.filter((x) => x.kind === "down")) expect(s.end).toBeLessThan(s.start);
    expect(steps.map((s) => s.label)).not.toContain("Other");
  });
  it("shows Other when non-zero", () => {
    expect(toWaterfallSteps({ ...base, other: 300 }).map((s) => s.label)).toContain("Other");
  });
});
