import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { TikTokStatus } from "../api/types";
import { renderApp, routeFetch } from "../test-utils";
import { TikTokCard } from "./TikTokCard";

afterEach(() => vi.unstubAllGlobals());

const OFF: TikTokStatus = {
  available: false, connected: false, needs_reconnect: false, channel_id: "c1", last_synced_at: null, last_error: null,
};

it("stays hidden until the server is configured", async () => {
  const fetchMock = routeFetch({ "/api/v1/tiktok/status": OFF });
  const { container } = renderApp(<TikTokCard />);
  await waitFor(() => expect(fetchMock).toHaveBeenCalled());
  expect(container).toBeEmptyDOMElement();
});

it("offers to connect, and explains a refused authorization", async () => {
  routeFetch({ "/api/v1/tiktok/status": { ...OFF, available: true } });
  renderApp(<TikTokCard />, "/channels?tiktok=scope");
  expect(await screen.findByRole("button", { name: "Connect TikTok Shop" })).toBeEnabled();
  expect(screen.getByText(/permission to read Finance Information/)).toBeInTheDocument();
});

it("asks to reconnect, and confirms before disconnecting", async () => {
  const fetchMock = routeFetch({
    "/api/v1/tiktok/status": { ...OFF, available: true, connected: true, needs_reconnect: true, last_error: "Reconnect needed: expired" },
    "/api/v1/tiktok/disconnect": { ...OFF, available: true },
  });
  renderApp(<TikTokCard />);
  expect(await screen.findByRole("button", { name: "Reconnect TikTok Shop" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Disconnect TikTok Shop" }));
  expect(fetchMock.mock.calls.some(([u]) => String(u).includes("disconnect"))).toBe(false);
  await userEvent.click(screen.getByRole("button", { name: "Yes, disconnect" }));
  expect(await screen.findByRole("button", { name: "Connect TikTok Shop" })).toBeInTheDocument();
});
