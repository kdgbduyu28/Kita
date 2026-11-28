import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { EventOut, OrderDetailOut } from "../api/types";
import { renderApp, routeFetch } from "../test-utils";
import { Ledger } from "./Ledger";

afterEach(() => vi.unstubAllGlobals());

function ev(id: string, amount: number, type = "sale"): EventOut {
  return { id, occurred_on: "2026-11-10", channel_id: "c1", channel_kind: "shopee", type, amount, order_id: "o1", order_external_id: "SH-1", payout_id: null };
}

const ORDER: OrderDetailOut = {
  id: "o1", external_id: "SH-1", channel_kind: "shopee", placed_at: "2026-11-10T03:00:00Z", placed_on: "2026-11-10",
  delivered_on: "2026-11-12", completed_on: "2026-11-15", status: "completed", payment_method: "cod", gross: 100_000, platform_voucher: 0,
  lines: [{ title: "Canvas Tote", sku: "LB-TOT", qty: 1, unit_price: 100_000 }],
  events: [ev("e1", 100_000), ev("e2", -8_000, "commission"), ev("e3", -475, "withholding_tax")],
  payouts: [],
};

it("filters by type, loads more and opens the order drawer", async () => {
  const fetchMock = routeFetch({
    "/api/v1/channels": [{ id: "c1", kind: "shopee", display_name: "Shopee", status: "active" }],
    "/api/v1/ledger/events": (url: string) =>
      url.includes("cursor=") ? { items: [ev("e9", 500)], next_cursor: null } : { items: [ev("e1", 100_000), ev("e2", -8_000, "commission")], next_cursor: "abc" },
    "/api/v1/orders/o1": ORDER,
  });
  renderApp(<Ledger />, "/ledger");

  await userEvent.selectOptions(await screen.findByLabelText("Event types"), ["sale"]);
  await waitFor(() => expect(fetchMock.mock.calls.some(([u]) => String(u).includes("type=sale"))).toBe(true));

  await userEvent.click(await screen.findByRole("button", { name: "Load more" }));
  expect(await screen.findByText("₱5.00")).toBeInTheDocument();

  await userEvent.click(screen.getAllByRole("button", { name: "SH-1" })[0]);
  const drawer = await screen.findByRole("dialog", { name: "Order details" });
  expect(await within(drawer).findByTestId("order-net")).toHaveTextContent("₱915.25");
});
