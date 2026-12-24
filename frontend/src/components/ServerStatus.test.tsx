import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import App from "../App";
import { AuthProvider } from "../auth/AuthProvider";
import { renderApp } from "../test-utils";

afterEach(() => vi.unstubAllGlobals());

it("offers a retry when the server can't be reached, then opens the app", async () => {
  const fetchMock = vi
    .fn()
    .mockResolvedValueOnce(new Response("Bad Gateway", { status: 502 }))
    .mockResolvedValue(new Response(JSON.stringify({ detail: "not signed in" }), { status: 401 }));
  vi.stubGlobal("fetch", fetchMock);
  renderApp(
    <AuthProvider>
      <App />
    </AuthProvider>,
  );
  expect(await screen.findByRole("heading", { name: "Couldn’t reach the server" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Try the demo" })).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByRole("button", { name: "Try the demo" })).toBeInTheDocument();
});
