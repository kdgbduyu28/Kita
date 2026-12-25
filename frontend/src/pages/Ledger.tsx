import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api, query } from "../api/client";
import type { ChannelOut, EventPage } from "../api/types";
import { OrderDrawer } from "../components/OrderDrawer";
import { CHANNEL_LABELS, EVENT_LABELS } from "../lib/labels";
import { formatPhp } from "../lib/money";

export function Ledger() {
  const [params, setParams] = useSearchParams();
  const [openOrder, setOpenOrder] = useState<string | null>(null);
  const filters = {
    channel_id: params.get("channel_id"),
    type: params.getAll("type"),
    date_from: params.get("date_from"),
    date_to: params.get("date_to"),
  };

  const channels = useQuery({ queryKey: ["channels"], queryFn: () => api<ChannelOut[]>("/channels") });
  const events = useInfiniteQuery({
    queryKey: ["events", filters],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) =>
      api<EventPage>(`/ledger/events${query({ ...filters, cursor: pageParam, limit: "50" })}`),
    getNextPageParam: (last) => last.next_cursor,
  });

  function setFilter(key: string, value: string | string[] | null) {
    const next = new URLSearchParams(params);
    next.delete(key);
    for (const v of Array.isArray(value) ? value : value ? [value] : []) next.append(key, v);
    setParams(next);
  }

  const rows = events.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-semibold">Ledger</h1>
      <div className="card flex flex-wrap items-end gap-3 text-sm">
        <label className="flex flex-col gap-1">
          Channel
          <select className="field" value={filters.channel_id ?? ""} onChange={(e) => setFilter("channel_id", e.target.value || null)}>
            <option value="">All channels</option>
            {channels.data?.map((c) => (
              <option key={c.id} value={c.id}>
                {c.display_name}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          Type
          <select
            className="field h-24"
            multiple
            aria-label="Event types"
            value={filters.type}
            onChange={(e) => setFilter("type", Array.from(e.target.selectedOptions, (o) => o.value))}
          >
            {Object.entries(EVENT_LABELS).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1">
          From
          <input className="field" type="date" value={filters.date_from ?? ""} onChange={(e) => setFilter("date_from", e.target.value || null)} />
        </label>
        <label className="flex flex-col gap-1">
          To
          <input className="field" type="date" value={filters.date_to ?? ""} onChange={(e) => setFilter("date_to", e.target.value || null)} />
        </label>
        {params.toString() && (
          <button className="btn-ghost py-1" onClick={() => setParams(new URLSearchParams())}>
            Clear filters
          </button>
        )}
      </div>

      <div className="card overflow-x-auto p-0">
        <table className="w-full text-sm">
          <thead className="border-b border-stone-200 text-left text-xs uppercase muted">
            <tr>
              <th className="px-4 py-2">Date</th>
              <th className="px-4 py-2">Channel</th>
              <th className="px-4 py-2">Type</th>
              <th className="px-4 py-2">Order</th>
              <th className="px-4 py-2 text-right">Amount</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {rows.map((e) => (
              <tr key={e.id}>
                <td className="whitespace-nowrap px-4 py-2 tabular-nums">{e.occurred_on}</td>
                <td className="px-4 py-2">{CHANNEL_LABELS[e.channel_kind] ?? e.channel_kind}</td>
                <td className="px-4 py-2">
                  {EVENT_LABELS[e.type] ?? e.type}
                  {e.detail && <span className="block text-xs muted">{e.detail}</span>}
                </td>
                <td className="px-4 py-2">
                  {e.order_id ? (
                    <button className="text-kita-700 hover:underline" onClick={() => setOpenOrder(e.order_id)}>
                      {e.order_external_id}
                    </button>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td className={`px-4 py-2 text-right tabular-nums ${e.amount < 0 ? "text-red-700" : ""}`}>{formatPhp(e.amount)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {events.isLoading && <p className="p-4 muted">Loading…</p>}
        {!events.isLoading && rows.length === 0 && <p className="p-4 muted">No money events match these filters.</p>}
      </div>
      {events.hasNextPage && (
        <button className="btn-ghost" disabled={events.isFetchingNextPage} onClick={() => void events.fetchNextPage()}>
          {events.isFetchingNextPage ? "Loading…" : "Load more"}
        </button>
      )}
      {openOrder && <OrderDrawer orderId={openOrder} onClose={() => setOpenOrder(null)} />}
    </div>
  );
}
