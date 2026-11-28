import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ApiError, api } from "../api/client";
import type { ChannelHealth } from "../api/types";

type Kind = "paymongo" | "xendit" | "shopify";
const HELP: Record<Kind, string> = {
  paymongo: "Use a test secret key (sk_test_…) from the PayMongo dashboard.",
  xendit: "Use a development secret key (xnd_development_…) from Xendit.",
  shopify: "Create a custom app in a Shopify dev store with read_orders, then paste its Admin API token.",
};

export function LiveConnections() {
  const qc = useQueryClient();
  const health = useQuery({ queryKey: ["channel-health"], queryFn: () => api<ChannelHealth[]>("/channels/health"), refetchInterval: 15_000 });
  const [kind, setKind] = useState<Kind>("paymongo");
  const [secret, setSecret] = useState("");
  const [shop, setShop] = useState("");
  const [error, setError] = useState<string | null>(null);

  const connect = useMutation({
    mutationFn: () =>
      api<ChannelHealth>("/channels/connect", {
        method: "POST",
        body: JSON.stringify(
          kind === "shopify"
            ? { kind, display_name: "Website (Shopify)", shop, token: secret }
            : { kind, display_name: kind === "paymongo" ? "PayMongo" : "Xendit", secret_key: secret },
        ),
      }),
    onSuccess: () => {
      setSecret("");
      setError(null);
      void qc.invalidateQueries({ queryKey: ["channel-health"] });
      void qc.invalidateQueries({ queryKey: ["channels"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Couldn't connect."),
  });
  const sync = useMutation({
    mutationFn: (id: string) => api(`/channels/${id}/sync`, { method: "POST" }),
    onSuccess: () => void qc.invalidateQueries({ queryKey: ["channel-health"] }),
  });

  function submit(e: FormEvent) {
    e.preventDefault();
    connect.mutate();
  }

  const live = health.data?.filter((c) => c.connected) ?? [];
  return (
    <section className="card space-y-4">
      <div>
        <h2 className="font-medium">Live connections</h2>
        <p className="text-xs muted">Kita reads payments and payouts; it never moves money. Keys are encrypted and never shown again.</p>
      </div>
      <form className="flex flex-wrap items-end gap-3 text-sm" onSubmit={submit}>
        <label className="flex flex-col gap-1">Service
          <select className="field" value={kind} onChange={(e) => setKind(e.target.value as Kind)}>
            <option value="paymongo">PayMongo</option>
            <option value="xendit">Xendit</option>
            <option value="shopify">Shopify store</option>
          </select>
        </label>
        {kind === "shopify" && (
          <label className="flex flex-col gap-1">Store domain
            <input className="field w-60" value={shop} onChange={(e) => setShop(e.target.value)} placeholder="your-store.myshopify.com" />
          </label>
        )}
        <label className="flex flex-col gap-1">{kind === "shopify" ? "Admin API token" : "Secret key"}
          <input className="field w-72" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />
        </label>
        <button className="btn-primary" disabled={!secret || connect.isPending}>Connect</button>
      </form>
      <p className="text-xs muted">{HELP[kind]}</p>
      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      {live.length > 0 && (
        <ul className="divide-y divide-stone-100 text-sm">
          {live.map((c) => (
            <li key={c.id} className="space-y-1 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{c.display_name}</span>
                <span className={c.last_error ? "text-red-700" : "muted"}>
                  {c.last_error ? `Failing: ${c.last_error}` : c.last_synced_at ? `Synced ${new Date(c.last_synced_at).toLocaleString()}` : "Waiting for first sync"}
                </span>
                <button className="btn-ghost py-1" onClick={() => sync.mutate(c.id)}>Sync now</button>
              </div>
              {c.runs.length > 0 && (
                <table className="w-full text-xs muted">
                  <tbody>
                    {c.runs.slice(0, 5).map((r) => (
                      <tr key={r.started_at}>
                        <td className="pr-2">{new Date(r.started_at).toLocaleString()}</td>
                        <td className={`pr-2 ${r.status === "failed" ? "text-red-700" : ""}`}>{r.status}</td>
                        <td className="pr-2">{r.fetched} fetched, {r.created} new, {r.duplicates} already there{r.retries ? `, ${r.retries} retries` : ""}</td>
                        <td>{r.error}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
