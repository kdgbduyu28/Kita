import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { ExceptionOut } from "../api/types";
import { renderApp, routeFetch } from "../test-utils";
import { Exceptions } from "./Exceptions";

afterEach(() => vi.unstubAllGlobals());

const EXC: ExceptionOut = {
  id: "x1", kind: "payout_mismatch", severity: "high", status: "open",
  title: "Lazada payout LAZADA-PO-00012 on Jun 10 is ₱1,204.00 short", amount: 120_400, channel_id: "c2",
  evidence: { payout_ids: ["p1"] }, explanation: "Lazada paid less than its orders add up to.",
  explanation_method: "template", explanation_route: null, detected_on: "2026-11-28", resolution_note: null,
};

it("lists open exceptions and resolves one", async () => {
  let resolvedWith: unknown = null;
  routeFetch({
    "/api/v1/exceptions/x1/resolve": (_u: string, init?: RequestInit) => {
      resolvedWith = JSON.parse(String(init?.body));
      return { ...EXC, status: "resolved" };
    },
    "/api/v1/exceptions": [EXC],
    // The summary card has its own test; here it is simply unavailable.
    "/api/v1/exceptions/weekly": () => {
      throw new Error("offline");
    },
  });
  renderApp(<Exceptions />);
  expect(await screen.findByText(EXC.title)).toBeInTheDocument();
  expect(screen.getByText("₱1,204.00")).toBeInTheDocument();
  expect(screen.getByText("Kita's built-in explanation")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Mark resolved" }));
  await waitFor(() => expect(resolvedWith).toEqual({ status: "resolved", note: "" }));
});
