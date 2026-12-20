import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { ExceptionOut } from "../api/types";
import { WeeklySummary } from "../components/WeeklySummary";
import { KIND_LABELS, SEVERITY_STYLE } from "../lib/exceptions";
import { formatPhp } from "../lib/money";

type Tab = "open" | "resolved" | "ignored";

export function Exceptions() {
  const qc = useQueryClient();
  const [tab, setTab] = useState<Tab>("open");
  const list = useQuery({ queryKey: ["exceptions", tab], queryFn: () => api<ExceptionOut[]>(`/exceptions?status=${tab}`) });
  const [error, setError] = useState<string | null>(null);

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["exceptions"] });
    void qc.invalidateQueries({ queryKey: ["overview"] });
  };
  const resolve = useMutation({
    mutationFn: ({ id, status }: { id: string; status: "resolved" | "ignored" }) =>
      api<ExceptionOut>(`/exceptions/${id}/resolve`, { method: "POST", body: JSON.stringify({ status, note: "" }) }),
    onSuccess: refresh,
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Couldn't update it."),
  });
  const explain = useMutation({
    mutationFn: (id: string) => api<ExceptionOut>(`/exceptions/${id}/explain`, { method: "POST" }),
    onSuccess: refresh,
    onError: (e) => setError(e instanceof ApiError ? e.detail : "The AI couldn't answer."),
  });
  const rerun = useMutation({
    mutationFn: () => api<{ created: number; auto_resolved: number }>("/reconciliation/run", { method: "POST" }),
    onSuccess: refresh,
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Exceptions</h1>
        <button className="btn-ghost" disabled={rerun.isPending} onClick={() => rerun.mutate()}>
          {rerun.isPending ? "Checking…" : "Run reconciliation"}
        </button>
      </div>
      {rerun.data && (
        <p className="text-sm muted">
          {rerun.data.created} new, {rerun.data.auto_resolved} resolved since the last check.
        </p>
      )}
      <WeeklySummary />
      <div className="flex gap-1" role="tablist">
        {(["open", "resolved", "ignored"] as Tab[]).map((t) => (
          <button
            key={t}
            role="tab"
            aria-selected={tab === t}
            className={`rounded-md px-3 py-1 text-sm capitalize ${tab === t ? "bg-kita-600 text-white" : "text-stone-600 hover:bg-stone-100"}`}
            onClick={() => setTab(t)}
          >
            {t}
          </button>
        ))}
      </div>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {list.isLoading && <p className="muted">Loading…</p>}
      {list.data?.length === 0 && <p className="card muted">Nothing here. Kita checks every payout against its orders and your deposits.</p>}
      <ul className="space-y-3">
        {list.data?.map((e) => (
          <li key={e.id} className="card space-y-2">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <span className={`mr-2 rounded px-1.5 py-0.5 text-xs font-medium uppercase ${SEVERITY_STYLE[e.severity]}`}>{e.severity}</span>
                <span className="text-xs muted">{KIND_LABELS[e.kind] ?? e.kind}</span>
                <h2 className="mt-1 font-medium">{e.title}</h2>
              </div>
              {e.amount !== 0 && <span className="tabular-nums font-semibold">{formatPhp(Math.abs(e.amount))}</span>}
            </div>
            {e.explanation && (
              <div className="whitespace-pre-line rounded-md bg-stone-50 p-3 text-sm">
                {e.explanation}
                <p className="mt-2 text-xs muted">
                  {e.explanation_method === "llm" ? `Explained by AI (${e.explanation_route}). Check it against the evidence.` : "Kita's built-in explanation"}
                </p>
              </div>
            )}
            {e.status === "open" ? (
              <div className="flex flex-wrap gap-2">
                <button className="btn-primary py-1" disabled={resolve.isPending} onClick={() => resolve.mutate({ id: e.id, status: "resolved" })}>
                  Mark resolved
                </button>
                <button className="btn-ghost py-1" disabled={resolve.isPending} onClick={() => resolve.mutate({ id: e.id, status: "ignored" })}>
                  Ignore
                </button>
                <button className="btn-ghost py-1" disabled={explain.isPending} onClick={() => explain.mutate(e.id)}>
                  {explain.isPending && explain.variables === e.id ? "Asking…" : "Ask AI to explain"}
                </button>
              </div>
            ) : (
              <p className="text-xs muted">
                {e.status} {e.resolution_note ? `· ${e.resolution_note}` : ""}
              </p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
