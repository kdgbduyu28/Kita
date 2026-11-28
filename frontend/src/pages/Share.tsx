import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { api } from "../api/client";
import type { ShareOut } from "../api/types";

export function Share() {
  const qc = useQueryClient();
  const links = useQuery({ queryKey: ["share-links"], queryFn: () => api<ShareOut[]>("/share-links") });
  const [label, setLabel] = useState("");
  const [days, setDays] = useState(30);
  const [months, setMonths] = useState(6);
  const [created, setCreated] = useState<ShareOut | null>(null);

  const create = useMutation({
    mutationFn: () => api<ShareOut>("/share-links", { method: "POST", body: JSON.stringify({ label, days, months, include_forecast: true }) }),
    onSuccess: (s) => {
      setCreated(s);
      setLabel("");
      void qc.invalidateQueries({ queryKey: ["share-links"] });
    },
  });
  const revoke = useMutation({
    mutationFn: (id: string) => api<ShareOut>(`/share-links/${id}/revoke`, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["share-links"] }),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    if (label.trim()) create.mutate();
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Share with a lender</h1>
        <p className="mt-1 max-w-2xl text-sm muted">
          A read-only report of your verified cash, payout reliability, forecast and borrowing capacity. No shopper data. Lenders open it without an account; their systems can read the same report as JSON.
        </p>
      </div>
      <form className="card flex flex-wrap items-end gap-3 text-sm" onSubmit={submit}>
        <label className="flex flex-col gap-1">Who is it for?
          <input className="field w-56" value={label} onChange={(e) => setLabel(e.target.value)} placeholder="e.g. BPI SME loans" maxLength={120} />
        </label>
        <label className="flex flex-col gap-1">History
          <select className="field" value={months} onChange={(e) => setMonths(Number(e.target.value))}>
            {[3, 6, 12].map((m) => <option key={m} value={m}>{m} months</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">Expires after
          <select className="field" value={days} onChange={(e) => setDays(Number(e.target.value))}>
            {[7, 30, 90].map((d) => <option key={d} value={d}>{d} days</option>)}
          </select>
        </label>
        <button className="btn-primary" disabled={!label.trim() || create.isPending}>Create link</button>
      </form>
      {created?.url && (
        <div className="card space-y-1 text-sm">
          <p className="font-medium">Link created. Copy it now; Kita won't show it again.</p>
          <code className="block break-all rounded bg-stone-100 p-2 text-xs">{created.url}</code>
          <p className="text-xs muted">JSON for lender systems: {created.url.replace("/r/", "/api/v1/lender/reports/")}</p>
        </div>
      )}
      <section className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-stone-200 text-left text-xs uppercase muted">
            <tr><th className="px-4 py-2">For</th><th className="px-4 py-2">Expires</th><th className="px-4 py-2">Views</th><th className="px-4 py-2" /></tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {links.data?.map((l) => (
              <tr key={l.id}>
                <td className="px-4 py-2">{l.label}</td>
                <td className="px-4 py-2">{l.revoked ? "Revoked" : l.expires_at.slice(0, 10)}</td>
                <td className="px-4 py-2">{l.views}{l.last_viewed_at ? `, last ${l.last_viewed_at.slice(0, 10)}` : ""}</td>
                <td className="px-4 py-2 text-right">
                  {!l.revoked && <button className="btn-ghost py-1" onClick={() => revoke.mutate(l.id)}>Revoke</button>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {links.data?.length === 0 && <p className="p-4 muted">No links yet.</p>}
      </section>
    </div>
  );
}
