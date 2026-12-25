import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { api } from "../api/client";
import type { OrderDetailOut } from "../api/types";
import { CHANNEL_LABELS, EVENT_LABELS, STATUS_LABELS } from "../lib/labels";
import { formatPhp } from "../lib/money";

export function OrderDrawer({ orderId, onClose }: { orderId: string; onClose: () => void }) {
  const { data, isLoading, error } = useQuery({
    queryKey: ["order", orderId],
    queryFn: () => api<OrderDetailOut>(`/orders/${orderId}`),
  });
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const net = data?.events.reduce((s, e) => s + e.amount, 0) ?? 0;
  return (
    <div className="fixed inset-0 z-20 flex justify-end bg-stone-900/30" onClick={onClose}>
      <aside
        role="dialog"
        aria-label="Order details"
        className="h-full w-full max-w-md overflow-y-auto bg-white p-5 shadow-xl"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-start justify-between">
          <h2 className="text-lg font-semibold">{data?.external_id ?? "Order"}</h2>
          <button className="btn-ghost px-2 py-1" onClick={onClose} aria-label="Close">
            ✕
          </button>
        </div>
        {isLoading && <p className="mt-4 muted">Loading…</p>}
        {error && <p className="mt-4 text-red-700">Couldn’t load this order.</p>}
        {data && (
          <div className="mt-4 space-y-5 text-sm">
            <p className="muted">
              {CHANNEL_LABELS[data.channel_kind] ?? data.channel_kind} · {STATUS_LABELS[data.status] ?? data.status} ·{" "}
              {data.payment_method.toUpperCase()} · placed {data.placed_on}
            </p>
            <section>
              <h3 className="mb-1 font-medium">Items</h3>
              <ul className="divide-y divide-stone-100">
                {data.lines.map((l, i) => (
                  <li key={i} className="flex justify-between gap-3 py-1.5">
                    <span>
                      {l.qty} × {l.title}
                    </span>
                    <span className="tabular-nums">{formatPhp(l.qty * l.unit_price)}</span>
                  </li>
                ))}
              </ul>
              {data.platform_voucher > 0 && (
                <p className="mt-1 text-xs muted">Platform-funded voucher {formatPhp(data.platform_voucher)} (doesn’t reduce your money)</p>
              )}
            </section>
            <section>
              <h3 className="mb-1 font-medium">Money events</h3>
              <ul className="divide-y divide-stone-100">
                {data.events.map((e) => (
                  <li key={e.id} className="flex justify-between gap-3 py-1.5">
                    <span>
                      {EVENT_LABELS[e.type] ?? e.type} <span className="muted">· {e.occurred_on}</span>
                      {e.detail && <span className="block text-xs muted">{e.detail}</span>}
                    </span>
                    <span className={`tabular-nums ${e.amount < 0 ? "text-red-700" : ""}`}>{formatPhp(e.amount)}</span>
                  </li>
                ))}
                <li className="flex justify-between py-1.5 font-semibold">
                  <span>Net for this order</span>
                  <span className="tabular-nums" data-testid="order-net">
                    {formatPhp(net)}
                  </span>
                </li>
              </ul>
            </section>
            <section>
              <h3 className="mb-1 font-medium">Paid out in</h3>
              {data.payouts.length === 0 ? (
                <p className="muted">Not paid out yet.</p>
              ) : (
                <ul>
                  {data.payouts.map((p) => (
                    <li key={p.id} className="flex justify-between py-1">
                      <span>
                        {p.external_id} · {p.paid_on} → {p.destination === "gcash" ? "GCash" : "bank"}
                      </span>
                      <span className="tabular-nums">{formatPhp(p.amount)}</span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          </div>
        )}
      </aside>
    </div>
  );
}
