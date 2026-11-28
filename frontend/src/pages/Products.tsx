import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { MatchOut, ProductOut } from "../api/types";
import { formatPhp } from "../lib/money";

export function Products() {
  const qc = useQueryClient();
  const products = useQuery({ queryKey: ["products"], queryFn: () => api<ProductOut[]>("/products") });
  const queue = useQuery({ queryKey: ["matching", "proposed"], queryFn: () => api<MatchOut[]>("/matching?status=proposed") });
  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["matching"] });
    void qc.invalidateQueries({ queryKey: ["products"] });
  };
  const decide = useMutation({
    mutationFn: ({ id, productId }: { id: string; productId: string | null }) =>
      api(`/matching/${id}/decide`, { method: "POST", body: JSON.stringify({ product_id: productId }) }),
    onSuccess: refresh,
  });
  const rerun = useMutation({ mutationFn: () => api<Record<string, number>>("/matching/run", { method: "POST" }), onSuccess: refresh });
  const channels = Array.from(new Set((products.data ?? []).flatMap((p) => Object.keys(p.sales_by_channel)))).sort();

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Products</h1>
        <button className="btn-ghost" disabled={rerun.isPending} onClick={() => rerun.mutate()}>
          {rerun.isPending ? "Matching…" : "Match new listings"}
        </button>
      </div>

      {queue.data && queue.data.length > 0 && (
        <section className="card space-y-3">
          <h2 className="font-medium">Check these matches ({queue.data.length})</h2>
          <p className="text-xs muted">Kita wasn't sure enough to link these listings to a product on its own.</p>
          <ul className="divide-y divide-stone-100 text-sm">
            {queue.data.map((m) => (
              <li key={m.id} className="space-y-1 py-2">
                <p>
                  <span className="font-medium">{m.listing_title}</span> <span className="muted">· {m.channel}{m.listing_sku ? ` · ${m.listing_sku}` : ""}</span>
                </p>
                <p className="text-xs muted">{m.reason} ({Math.round(m.confidence * 100)}%{m.route ? `, ${m.route}` : ""})</p>
                <div className="flex flex-wrap gap-2">
                  {m.candidates.map((c) => (
                    <button key={c.product_id} className={c.product_id === m.product_id ? "btn-primary py-1" : "btn-ghost py-1"}
                      onClick={() => decide.mutate({ id: m.id, productId: c.product_id })}>
                      {c.name}
                    </button>
                  ))}
                  <button className="btn-ghost py-1 text-red-700" onClick={() => decide.mutate({ id: m.id, productId: null })}>None of these</button>
                </div>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-stone-200 text-left text-xs uppercase muted">
            <tr>
              <th className="px-4 py-2">Product</th>
              {channels.map((c) => <th key={c} className="px-4 py-2 text-right">{c}</th>)}
              <th className="px-4 py-2 text-right">Total</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {products.data?.map((p) => (
              <tr key={p.id}>
                <td className="px-4 py-2">
                  <div>{p.name}</div>
                  <div className="text-xs muted">{p.sku_base} · {p.listings} listings</div>
                </td>
                {channels.map((c) => (
                  <td key={c} className="px-4 py-2 text-right tabular-nums">{p.sales_by_channel[c] ? formatPhp(p.sales_by_channel[c]) : "—"}</td>
                ))}
                <td className="px-4 py-2 text-right font-medium tabular-nums">{formatPhp(Object.values(p.sales_by_channel).reduce((a, b) => a + b, 0))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </div>
  );
}
