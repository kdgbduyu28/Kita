import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { ImportOut, RepairOut } from "../api/types";
import { AuthProvider } from "../auth/AuthProvider";
import { Channels } from "../pages/Channels";
import { renderApp, routeFetch } from "../test-utils";
import { EarlierReports } from "./EarlierReports";
import { ImportCheck } from "./ImportCheck";

afterEach(() => vi.unstubAllGlobals());

const CHECK: RepairOut = {
  import_id: "i1", plan_id: "p1", applied: false, rows_total: 4, rows_present: 1, rows_missing: 1,
  missing: [{ row: 3, order: "A1", settled_on: "2026-11-02", amount: 46_000 }], change: 46_000,
  rows_conflicting: 1, conflicts: [{ row: 4, order: "B2", reason: "your ledger has ₱990.00 as sale" }],
  rows_left_out: 1, left_out: [{ row: 5, order: "C3", reason: "missing net amount" }],
};
const CLEAN: RepairOut = {
  ...CHECK, rows_total: 1, rows_missing: 0, missing: [], change: 0, rows_conflicting: 0, conflicts: [], rows_left_out: 0, left_out: [],
};

it("shows what is missing, and adds it only when asked", async () => {
  const posted: unknown[] = [];
  routeFetch({
    "/api/v1/imports/i1/repair": (_u: string, init?: RequestInit) => {
      if (init?.method !== "POST") return CHECK;
      posted.push(JSON.parse(String(init.body)));
      return { ...CHECK, applied: true };
    },
  });
  renderApp(<ImportCheck importId="i1" />);
  expect(await screen.findByText(/1 row of this report is missing from your ledger/)).toBeInTheDocument();
  expect(screen.getByRole("table", { name: "Rows missing from your ledger" })).toHaveTextContent("₱460.00");
  expect(screen.getByText(/Row 4 \(B2\): your ledger has ₱990.00/)).toBeInTheDocument();
  expect(screen.getByText(/Row 5 \(C3\): missing net amount/)).toBeInTheDocument();
  expect(posted).toEqual([]);
  await userEvent.click(screen.getByRole("button", { name: "Add 1 row" }));
  expect(await screen.findByText(/Your ledger total changed by ₱460.00/)).toBeInTheDocument();
  expect(posted).toEqual([{ plan_id: "p1" }]);
  expect(screen.queryByRole("button", { name: /^Add/ })).not.toBeInTheDocument();
});

it("says so when nothing is missing", async () => {
  routeFetch({ "/api/v1/imports/i1/repair": CLEAN });
  renderApp(<ImportCheck importId="i1" />);
  expect(await screen.findByText(/Every row of this report is in your ledger/)).toBeInTheDocument();
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

it("lists earlier reports without claiming anything is wrong with them", async () => {
  const fetchMock = routeFetch({
    "/api/v1/imports/earlier": [{ id: "i1", channel_id: "c1", filename: "nov.csv", rows_total: 1, created_at: "2026-12-01T00:00:00Z" }],
    "/api/v1/imports/i1/repair": CLEAN,
  });
  renderApp(<EarlierReports channels={[{ id: "c1", kind: "shopee", display_name: "Shopee", status: "active" }]} />);
  expect(fetchMock).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole("button", { name: "Show reports" }));
  await userEvent.click(await screen.findByRole("button", { name: "Check nov.csv" }));
  expect(await screen.findByText(/There is nothing to add/)).toBeInTheDocument();
});

it("checks a report that is uploaded a second time", async () => {
  const again: ImportOut = {
    id: "i1", channel_id: "c1", filename: "nov.csv", source: "upload", status: "imported", mapping: null, headers: [], preview: [],
    low_confidence: [], rows_total: 4, rows_imported: 4, rows_rejected: 0, rejected: [], already_present: null, duplicate: true,
    error: null, created_at: "2026-12-01T00:00:00Z",
  };
  routeFetch({
    "/api/v1/auth/me": { user_id: "u", email: "a@x.com", is_demo: false, seller: { id: "s", name: "A", slug: "a" } },
    "/api/v1/channels": [{ id: "c1", kind: "shopee", display_name: "Shopee", status: "active" }],
    "/api/v1/imports/fields": [],
    "/api/v1/imports/i1/repair": CHECK,
    "/api/v1/imports": again,
  });
  renderApp(
    <AuthProvider>
      <Channels />
    </AuthProvider>,
  );
  await userEvent.upload(await screen.findByLabelText("Upload Shopee report"), new File(["a"], "nov.csv"));
  expect(await screen.findByText(/uploaded this exact file before/)).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: "Add 1 row" })).toBeEnabled();
});
