import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { ChannelOut } from "../api/types";

export function XeroCard({ channels }: { channels: ChannelOut[] }) {
  const xero = channels.find((c) => c.kind === "xero");
  const [month, setMonth] = useState("2026-11");
  const [message, setMessage] = useState<string | null>(null);
  const status = new URLSearchParams(window.location.search).get("xero");
  const fail = (e: unknown) => setMessage(e instanceof ApiError ? e.detail : "Xero didn't answer.");

  const connect = useMutation({
    mutationFn: () => api<{ url: string }>("/xero/connect"),
    onSuccess: (r) => (window.location.href = r.url),
    onError: fail,
  });
  const journal = useMutation({
    mutationFn: () => api<{ journal_id: string }>("/xero/journals", { method: "POST", body: JSON.stringify({ month }) }),
    onSuccess: () => setMessage(`Draft journal for ${month} created in Xero. Review and post it there.`),
    onError: fail,
  });
  const bank = useMutation({
    mutationFn: () => api<{ fetched: number; created: number }>("/xero/bank-sync", { method: "POST" }),
    onSuccess: (r) => setMessage(`Imported ${r.created} new bank deposits (${r.fetched} read). Run reconciliation to match them.`),
    onError: fail,
  });

  return (
    <section className="card space-y-3 text-sm">
      <div>
        <h2 className="font-medium">Accounting: Xero</h2>
        <p className="text-xs muted">Send a monthly summary journal as a draft, and bring Xero's bank deposits into Kita for matching.</p>
      </div>
      {status === "failed" && <p className="text-red-700">Connecting Xero didn't work. Try again.</p>}
      {xero ? (
        <div className="flex flex-wrap items-end gap-3">
          <span className="muted">{xero.display_name}</span>
          <label className="flex flex-col gap-1">Month
            <input className="field w-28" value={month} onChange={(e) => setMonth(e.target.value)} placeholder="2026-11" />
          </label>
          <button className="btn-ghost py-1" disabled={journal.isPending} onClick={() => journal.mutate()}>Send draft journal</button>
          <button className="btn-ghost py-1" disabled={bank.isPending} onClick={() => bank.mutate()}>Import bank deposits</button>
        </div>
      ) : (
        <button className="btn-ghost" disabled={connect.isPending} onClick={() => connect.mutate()}>Connect Xero</button>
      )}
      {message && <p>{message}</p>}
    </section>
  );
}
