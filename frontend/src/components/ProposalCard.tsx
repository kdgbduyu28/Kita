import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { ProposalOut } from "../api/types";

const KIND_LABEL: Record<ProposalOut["kind"], string> = {
  resolve_exception: "Exception",
  decide_match: "Product match",
  create_share_link: "Lender link",
  rerun_reconciliation: "Reconciliation",
};

// Queries whose data an approved change can alter.
const AFFECTS: Record<ProposalOut["kind"], string[]> = {
  resolve_exception: ["exceptions", "overview"],
  decide_match: ["matching", "products"],
  create_share_link: ["share-links"],
  rerun_reconciliation: ["exceptions", "payouts", "overview"],
};

/** A change the copilot suggested. The summary is written by Kita's code from the checked
 * arguments, not by the model; the model's reason is shown separately. */
export function ProposalCard({ proposal, onDecided }: { proposal: ProposalOut; onDecided?: (p: ProposalOut) => void }) {
  const qc = useQueryClient();
  const [p, setP] = useState(proposal);
  const [error, setError] = useState<string | null>(null);
  const decide = useMutation({
    mutationFn: (action: "approve" | "reject") => api<ProposalOut>(`/copilot/proposals/${p.id}/${action}`, { method: "POST" }),
    onSuccess: async (next) => {
      setP(next);
      setError(null);
      onDecided?.(next);
      await qc.invalidateQueries({ queryKey: ["proposals"] });
      if (next.status === "approved") {
        await Promise.all(AFFECTS[next.kind].map((k) => qc.invalidateQueries({ queryKey: [k] })));
      }
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Something went wrong."),
  });

  return (
    <div className="rounded-lg border border-amber-300 bg-amber-50 p-3 text-sm" data-testid="proposal">
      <p className="text-xs font-medium uppercase tracking-wide text-amber-900">Suggested change · {KIND_LABEL[p.kind]}</p>
      <p className="mt-1">{p.summary}</p>
      {p.reason && <p className="mt-1 text-xs muted">Copilot's reason: {p.reason}</p>}
      {p.status === "pending" ? (
        <div className="mt-2 flex gap-2">
          <button className="btn-primary py-1" disabled={decide.isPending} onClick={() => decide.mutate("approve")}>
            Approve
          </button>
          <button className="btn-ghost py-1" disabled={decide.isPending} onClick={() => decide.mutate("reject")}>
            Reject
          </button>
          <span className="self-center text-xs muted">Nothing changes until you approve.</span>
        </div>
      ) : (
        <p className={`mt-2 text-xs ${p.status === "failed" ? "text-red-700" : "muted"}`} role="status">
          {p.status === "approved" && "Done."}
          {p.status === "rejected" && "Rejected. Nothing changed."}
          {p.status === "expired" && "Expired. Ask the copilot again."}
          {p.status === "failed" && `Couldn't apply it: ${String(p.result?.error ?? "unknown error")}`}
        </p>
      )}
      {p.share_url && (
        <div className="mt-2 space-y-1">
          <p className="text-xs">Copy this link now. Kita doesn't keep it and can't show it again.</p>
          <code className="block break-all rounded bg-white p-2 text-xs">{p.share_url}</code>
        </div>
      )}
      {error && <p role="alert" className="mt-1 text-xs text-red-700">{error}</p>}
    </div>
  );
}
