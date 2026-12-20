import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { WeeklyOut } from "../api/types";
import { renderApp, routeFetch } from "../test-utils";
import { WeeklySummary } from "./WeeklySummary";

afterEach(() => vi.unstubAllGlobals());

const WEEK: WeeklyOut = {
  week_start: "2026-12-14", week_end: "2026-12-20", new_count: 1, new_amount: 120_400, settled_count: 0, settled_amount: 0,
  open_count: 3, open_amount: 250_000, open_by_kind: [], top_open: [],
  missing_2307s: [{ channel: "Lazada", period: "2026-Q3", withheld: 47_500, days_since_quarter_end: 59 }],
  text: "Kita weekly summary",
};

it("shows the week in pesos, the 2307 to chase, and copies the text", async () => {
  const user = userEvent.setup();
  routeFetch({ "/api/v1/exceptions/weekly": WEEK });
  renderApp(<WeeklySummary />);
  expect(await screen.findByText("₱2,500.00")).toBeInTheDocument();
  expect(screen.getByText("1 problem")).toBeInTheDocument();
  expect(screen.getByText(/Lazada, 2026-Q3: ₱475.00 withheld, quarter ended 59 days ago/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: "Copy as text" }));
  expect(await screen.findByRole("button", { name: "Copied" })).toBeInTheDocument();
  expect(await navigator.clipboard.readText()).toBe("Kita weekly summary");
});

it("stays out of the way when it can't load", async () => {
  const fetch = routeFetch({});
  const { container } = renderApp(<WeeklySummary />);
  await vi.waitFor(() => expect(fetch).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});
