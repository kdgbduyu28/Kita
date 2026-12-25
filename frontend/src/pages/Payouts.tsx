import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { api } from "../api/client";
import type { PayoutDetailOut, PayoutRowOut } from "../api/types";
import { KIND_LABELS } from "../lib/exceptions";
import { EVENT_LABELS } from "../lib/labels";
import { formatPhp } from "../lib/money";

export function Payouts() {
  const [onlyIssues, setOnlyIssues] = useState(false);
  const [open, setOpen] = useState<string | null>(null);
  const list = useQuery({
    queryKey: ["payouts", onlyIssues],
    queryFn: () => api<PayoutRowOut[]>(`/payouts?status=${onlyIssues ? "issues" : "all"}`),
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Payouts</h1>
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={onlyIssues} onChange={(e) => setOnlyIssues(e.target.checked)} />
          Only payouts with problems
        </label>
      </div>
      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-stone-200 text-left text-xs uppercase muted">
            <tr>
              <th className="px-4 py-2">Paid</th>
              <th className="px-4 py-2">Channel</th>
              <th className="px-4 py-2">Payout</th>
              <th className="px-4 py-2 text-right">Amount</th>
              <th className="px-4 py-2">Deposit</th>
              <th className="px-4 py-2">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {list.data?.map((p) => (
              <tr key={p.id} className="cursor-pointer hover:bg-stone-50" onClick={() => setOpen(p.id)}>
                <td className="px-4 py-2 tabular-nums">{p.paid_on}</td>
                <td className="px-4 py-2">{p.channel_name}</td>
                <td className="px-4 py-2">{p.external_id}</td>
                <td className="px-4 py-2 text-right tabular-nums">{formatPhp(p.amount)}</td>
                <td className="px-4 py-2 text-xs">
                  {p.deposit ? `${p.deposit.posted_on}${p.deposit.method === "combined" ? " (combined)" : ""}` : p.issues.includes("missing_deposit") ? <span className="text-red-700">not found</span> : <span className="muted">not seen yet</span>}
                </td>
                <td className="px-4 py-2 text-xs">
                  {p.issues.length === 0 && p.gap === 0 && p.events_total === 0 && p.amount !== 0 ? (
                    <span className="muted">Not itemised</span>
                  ) : p.issues.length === 0 && p.gap === 0 ? (
                    <span className="text-kita-700">Reconciled</span>
                  ) : (
                    <span className="text-amber-800">{p.issues.map((k) => KIND_LABELS[k] ?? k).join(", ") || `${formatPhp(p.gap)} gap`}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {list.isLoading && <p className="p-4 muted">Loading…</p>}
      </div>
      {open && <PayoutDrawer id={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function PayoutDrawer({ id, onClose }: { id: string; onClose: () => void }) {
  const { data } = useQuery({ queryKey: ["payout", id], queryFn: () => api<PayoutDetailOut>(`/payouts/${id}`) });
  return (
    <div className="fixed inset-0 z-20 flex justify-end bg-stone-900/30" onClick={onClose}>
      <aside role="dialog" aria-label="Payout details" className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex justify-between">
          <h2 className="text-lg font-semibold">{data?.external_id ?? "Payout"}</h2>
          <button className="btn-ghost px-2 py-1" aria-label="Close" onClick={onClose}>✕</button>
        </div>
        {data && (
          <div className="mt-4 space-y-4 text-sm">
            <p className="muted">{data.channel_name} · paid {data.paid_on}</p>
            <ul className="divide-y divide-stone-100">
              {Object.entries(data.breakdown).map(([type, amount]) => (
                <li key={type} className="flex justify-between py-1.5">
                  <span>{EVENT_LABELS[type] ?? type}</span>
                  <span className="tabular-nums">{formatPhp(amount)}</span>
                </li>
              ))}
              <li className="flex justify-between py-1.5 font-semibold">
                <span>Orders and fees add up to</span>
                <span className="tabular-nums">{formatPhp(data.events_total)}</span>
              </li>
              <li className="flex justify-between py-1.5 font-semibold">
                <span>{data.channel_name} paid</span>
                <span className="tabular-nums">{formatPhp(data.amount)}</span>
              </li>
              {data.gap !== 0 && (
                <li className="flex justify-between py-1.5 font-semibold text-red-700">
                  <span>{data.gap > 0 ? "Short by" : "Over by"}</span>
                  <span className="tabular-nums">{formatPhp(Math.abs(data.gap))}</span>
                </li>
              )}
            </ul>
            <p>
              Deposit:{" "}
              {data.deposit ? `${formatPhp(data.deposit.amount)} on ${data.deposit.posted_on} · ${data.deposit.description}` : <span className={data.issues.includes("missing_deposit") ? "text-red-700" : "muted"}>no matching deposit</span>}
            </p>
            <p className="muted">{data.orders.length} orders in this payout</p>
          </div>
        )}
      </aside>
    </div>
  );
}
