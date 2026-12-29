import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { ImportOut } from "../api/types";
import { AuthProvider } from "../auth/AuthProvider";
import { renderApp, routeFetch } from "../test-utils";
import { Channels } from "./Channels";

afterEach(() => vi.unstubAllGlobals());

const IMP: ImportOut = {
  id: "i1", channel_id: "c1", filename: "new.csv", source: "upload", status: "needs_review",
  mapping: {
    columns: [
      { field: "order_external_id", source: "Order No.", negate: false, confidence: 0.95 },
      { field: "net", source: null, negate: false, confidence: 0 },
    ],
    date_format: "%Y-%m-%d", header_row: 0, method: "llm", route: "ollama:qwen3:8b",
  },
  headers: ["Order No.", "Net Payout"], preview: [], low_confidence: ["net"],
  rows_total: 12, rows_imported: 0, rows_rejected: 0, rejected: [], already_present: null, duplicate: false, error: null,
  created_at: "2026-11-29T00:00:00Z",
};

it("uploads, lets you fix a low-confidence field, and imports", async () => {
  let confirmed: unknown = null;
  routeFetch({
    "/api/v1/auth/me": { user_id: "u", email: "a@x.com", is_demo: false, seller: { id: "s", name: "A", slug: "a" } },
    "/api/v1/channels": [{ id: "c1", kind: "shopee", display_name: "Shopee", status: "active" }],
    "/api/v1/imports/fields": [{ field: "net", help: "the final amount released" }],
    "/api/v1/imports/i1/confirm": (_u: string, init?: RequestInit) => {
      confirmed = JSON.parse(String(init?.body));
      return { ...IMP, status: "imported", rows_imported: 12, already_present: 0 };
    },
    "/api/v1/imports": IMP,
  });
  renderApp(
    <AuthProvider>
      <Channels />
    </AuthProvider>,
  );
  const input = await screen.findByLabelText("Upload Shopee report");
  await userEvent.upload(input, new File(["a,b"], "new.csv", { type: "text/csv" }));
  expect(await screen.findByText("Mapped by AI")).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Column for net"), "Net Payout");
  await userEvent.click(screen.getByRole("button", { name: "Import 12 rows" }));
  await waitFor(() => expect(screen.getByText(/Imported 12 rows/)).toBeInTheDocument());
  expect((confirmed as { columns: { field: string; source: string }[] }).columns.find((c) => c.field === "net")?.source).toBe("Net Payout");
});

it("shows why nothing was imported and keeps the columns open to fix", async () => {
  routeFetch({
    "/api/v1/auth/me": { user_id: "u", email: "a@x.com", is_demo: false, seller: { id: "s", name: "A", slug: "a" } },
    "/api/v1/channels": [{ id: "c1", kind: "shopee", display_name: "Shopee", status: "active" }],
    "/api/v1/imports/fields": [],
    "/api/v1/imports/i1/confirm": {
      ...IMP, error: "None of the rows could be imported.", rows_rejected: 60,
      rejected: [{ row: 2, order: "A1", reason: "missing net amount" }],
    },
    "/api/v1/imports": { ...IMP, low_confidence: ["settled_on"] },
  });
  renderApp(
    <AuthProvider>
      <Channels />
    </AuthProvider>,
  );
  await userEvent.upload(await screen.findByLabelText("Upload Shopee report"), new File(["a"], "new.csv"));
  expect(await screen.findByText(/Check the date format against your file/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Import 12 rows" }));
  expect(await screen.findByText("None of the rows could be imported.")).toBeInTheDocument();
  expect(screen.getByText(/Row 2 \(A1\): missing net amount/)).toBeInTheDocument();
  expect(screen.getByText("And 59 more")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Import 12 rows" })).toBeEnabled();
});

const DEMO = {
  "/api/v1/auth/me": { user_id: "u", email: "d@x.com", is_demo: true, seller: { id: "s", name: "D", slug: "d" } },
  "/api/v1/channels": [{ id: "c1", kind: "shopee", display_name: "Shopee", status: "active" }],
  "/api/v1/imports/fields": [],
  "/api/v1/demo/sample-reports": [{ name: "nov.csv", channel_kind: "shopee", description: "November" }],
};

it("says it is preparing a sample file, which can take a while", async () => {
  const routed = routeFetch({ ...DEMO, "/api/v1/imports": { ...IMP, source: "sample" } });
  let arrive: (r: Response) => void = () => {};
  vi.stubGlobal("fetch", (url: string, init?: RequestInit) =>
    url.endsWith("/nov.csv") ? new Promise<Response>((r) => (arrive = r)) : routed(url, init));
  renderApp(<AuthProvider><Channels /></AuthProvider>);
  const button = await screen.findByRole("button", { name: "Use this file" });
  await userEvent.click(button);
  expect(await screen.findByText(/Preparing the sample file/)).toBeInTheDocument();
  expect(button).toBeDisabled();
  arrive(new Response("a,b"));
  expect(await screen.findByText("Mapped by AI")).toBeInTheDocument();
  expect(screen.queryByText(/Preparing the sample file/)).not.toBeInTheDocument();
});

it("doesn't import an error page when the sample file fails", async () => {
  const fetchMock = routeFetch(DEMO); // the prefix also answers for the file, so make that one fail
  const failing = vi.fn(async (url: string, init?: RequestInit) =>
    url.endsWith("/nov.csv") ? new Response("busy", { status: 502 }) : fetchMock(url, init));
  vi.stubGlobal("fetch", failing);
  renderApp(<AuthProvider><Channels /></AuthProvider>);
  await userEvent.click(await screen.findByRole("button", { name: "Use this file" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't get the sample file");
  expect(failing.mock.calls.some(([, init]) => init?.method === "POST")).toBe(false);
});
