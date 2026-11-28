import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import App from "../App";
import { AuthProvider } from "../auth/AuthProvider";
import { renderApp, routeFetch } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

const ME = { user_id: "u", email: "demo@kita.local", is_demo: true, seller: { id: "s", name: "Lakbay Bags", slug: "lakbay-bags" } };

it("signs in to the demo and lands on the overview", async () => {
  let signedIn = false;
  const fetchMock = routeFetch({
    "/api/v1/auth/me": () => (signedIn ? ME : undefined),
    "/api/v1/auth/demo": () => {
      signedIn = true;
      return null;
    },
    "/api/v1/overview": { month: "2026-11", gross_sales: 0, seller_vouchers: 0, commission: 0, fees: 0, shipping: 0, refunds: 0, withholding: 0, other: 0, net: 0, received: 0, owed_by_channel: [], latest_month_with_data: "2026-11" },
  });
  // Unauthenticated /me returns 401.
  fetchMock.mockImplementationOnce(async () => new Response(JSON.stringify({ detail: "not signed in" }), { status: 401 }));

  renderApp(
    <AuthProvider>
      <App />
    </AuthProvider>,
    "/login",
  );
  await userEvent.click(await screen.findByRole("button", { name: "Try the demo" }));
  await waitFor(() => expect(screen.getByRole("heading", { name: "Overview" })).toBeInTheDocument());
  expect(fetchMock.mock.calls.some(([url, init]) => url === "/api/v1/auth/demo" && init?.method === "POST")).toBe(true);
  expect(screen.getByText("Lakbay Bags")).toBeInTheDocument();
});
