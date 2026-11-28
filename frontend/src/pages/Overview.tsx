import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, query } from "../api/client";
import type { OverviewOut } from "../api/types";
import { MonthPicker } from "../components/MonthPicker";
import { Waterfall } from "../components/Waterfall";
import { formatPhp } from "../lib/money";

const BUCKETS: (keyof OverviewOut)[] = [
  "gross_sales", "seller_vouchers", "commission", "fees", "shipping", "refunds", "withholding", "other",
];

export function Overview() {
  const [params, setParams] = useSearchParams();
  const month = params.get("month");
  const { data, isLoading, error } = useQuery({
    queryKey: ["overview", month],
    queryFn: () => api<OverviewOut>(`/overview${query({ month })}`),
  });

  // With no month chosen, jump to the latest month that has data (the demo ends Nov 2026).
  const latest = data?.latest_month_with_data;
  const shown = data?.month;
  useEffect(() => {
    if (!month && latest && shown && latest !== shown) setParams({ month: latest }, { replace: true });
  }, [month, latest, shown, setParams]);

  if (isLoading) return <p className="muted">Loading…</p>;
  if (error || !data) return <p className="text-red-700">Couldn’t load the overview.</p>;

  const empty = BUCKETS.every((k) => data[k] === 0);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-semibold">Overview</h1>
        <MonthPicker value={data.month} max={latest} onChange={(m) => setParams({ month: m })} />
      </div>

      <div className="grid gap-4 sm:grid-cols-3">
        <Stat label="Net after fees and taxes" value={data.net} />
        <Stat label="Received this month" value={data.received} hint="Payouts sent to your bank or GCash" />
        <Stat label="Gross sales" value={data.gross_sales} />
      </div>

      <section className="card">
        <h2 className="mb-2 font-medium">From gross sales to net</h2>
        {empty ? <p className="py-12 text-center muted">No sales this month.</p> : <Waterfall overview={data} />}
      </section>

      <div className="grid gap-4 md:grid-cols-3">
        <section className="card md:col-span-1">
          <h2 className="font-medium">Still owed to you</h2>
          <p className="text-xs muted">Earned but not yet paid out, by channel</p>
          {data.owed_by_channel.length === 0 ? (
            <p className="mt-3 text-sm muted">Nothing outstanding.</p>
          ) : (
            <ul className="mt-3 divide-y divide-stone-100 text-sm">
              {data.owed_by_channel.map((c) => (
                <li key={c.channel_id} className="flex justify-between py-2">
                  <span>{c.display_name}</span>
                  <span className="tabular-nums">{formatPhp(c.amount)}</span>
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="card">
          <h2 className="font-medium">Exceptions</h2>
          <p className="mt-1 text-3xl font-semibold tabular-nums">{data.open_exceptions}</p>
          <p className="text-sm muted">open problems found by reconciliation</p>
          <Link to="/exceptions" className="mt-2 inline-block text-sm text-kita-700 hover:underline">
            Review them →
          </Link>
        </section>
        <ComingSoon title="BIR 2307 certificates" body="Withholding by platform and quarter, and which certificates are missing." />
      </div>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: number; hint?: string }) {
  return (
    <div className="card">
      <p className="text-sm muted">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums">{formatPhp(value)}</p>
      {hint && <p className="mt-1 text-xs muted">{hint}</p>}
    </div>
  );
}

function ComingSoon({ title, body }: { title: string; body: string }) {
  return (
    <section className="card bg-stone-50">
      <h2 className="font-medium text-stone-600">
        {title} <span className="ml-1 text-[10px] uppercase muted">coming soon</span>
      </h2>
      <p className="mt-1 text-sm muted">{body}</p>
    </section>
  );
}
