import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import type { ProposalOut } from "../api/types";
import { renderApp, routeFetch } from "../test-utils";
import { ProposalCard } from "./ProposalCard";

afterEach(() => vi.unstubAllGlobals());

const P: ProposalOut = {
  id: "p1", message_id: "m1", kind: "create_share_link",
  summary: 'Create a lender link "BPI" showing 6 months of verified cash with the forecast, expiring in 30 days.',
  reason: "You asked for a link for your BPI loan officer.", status: "pending", result: null,
  expires_at: "2026-11-30T00:00:00Z", share_url: null,
};

it("shows Kita's summary and the model's reason separately, then the link once approved", async () => {
  routeFetch({
    "/api/v1/copilot/proposals/p1/approve": { ...P, status: "approved", result: { share_link_id: "s1" }, share_url: "https://kita.test/r/abc" },
  });
  renderApp(<ProposalCard proposal={P} />);
  expect(screen.getByText(P.summary)).toBeInTheDocument();
  expect(screen.getByText(/Copilot's reason:/)).toBeInTheDocument();
  expect(screen.getByText("Nothing changes until you approve.")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Approve" }));
  expect(await screen.findByText("https://kita.test/r/abc")).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
});

it("explains a proposal that could no longer be applied", async () => {
  routeFetch({
    "/api/v1/copilot/proposals/p1/approve": { ...P, kind: "resolve_exception", status: "failed", result: { error: "this exception is already resolved" } },
  });
  renderApp(<ProposalCard proposal={{ ...P, kind: "resolve_exception" }} />);
  await userEvent.click(screen.getByRole("button", { name: "Approve" }));
  expect(await screen.findByText(/already resolved/)).toBeInTheDocument();
});
