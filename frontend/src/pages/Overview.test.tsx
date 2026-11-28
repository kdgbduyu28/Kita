import { screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { OverviewOut } from "../api/types";
import { renderApp, routeFetch } from "../test-utils";
import { Overview } from "./Overview";

afterEach(() => vi.unstubAllGlobals());

const NOV: OverviewOut = {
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
  owed_by_channel: [{ channel_id: "c1", kind: "shopee", display_name: "Shopee", amount: 40_500 }],
  latest_month_with_data: "2026-11",
  open_exceptions: 0,
};

it("shows totals and what is still owed", async () => {
  routeFetch({ "/api/v1/overview": NOV });
  renderApp(<Overview />, "/?month=2026-11");
  expect(await screen.findByText("₱1,799.05")).toBeInTheDocument();
  expect(screen.getByText("₱1,394.05")).toBeInTheDocument();
  expect(screen.getByText("₱405.00")).toBeInTheDocument();
});

it("shows an empty state for a month with no sales", async () => {
  routeFetch({
    "/api/v1/overview": { ...NOV, month: "2025-01", gross_sales: 0, seller_vouchers: 0, commission: 0, fees: 0, shipping: 0, withholding: 0, net: 0, received: 0, owed_by_channel: [] },
  });
  renderApp(<Overview />, "/?month=2025-01");
  expect(await screen.findByText("No sales this month.")).toBeInTheDocument();
  expect(screen.getByText("Nothing outstanding.")).toBeInTheDocument();
});
