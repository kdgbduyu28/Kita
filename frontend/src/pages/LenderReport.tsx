import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { LenderReport } from "../api/types";
import { CapacityCard } from "../components/CapacityCard";
import { formatPhp } from "../lib/money";

export function LenderReportPage() {
  const { token = "" } = useParams();
  const { data, error, isLoading } = useQuery({
    queryKey: ["lender", token],
    queryFn: () => api<LenderReport>(`/lender/reports/${encodeURIComponent(token)}`),
    retry: false,
  });
  if (isLoading) return <p className="p-8 muted">Loading report…</p>;
  if (error || !data)
    return (
      <div className="mx-auto max-w-xl p-8">
        <h1 className="text-xl font-semibold">Report unavailable</h1>
        <p className="mt-2 muted">{error instanceof ApiError && error.status === 404 ? "This link has expired, was revoked, or isn't valid." : "Couldn't load the report."}</p>
      </div>
    );
  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 py-8">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <p className="text-sm font-semibold text-kita-700">Kita lender report</p>
          <h1 className="text-2xl font-semibold">{data.seller_name}</h1>
          <p className="text-sm muted">Data as of {data.as_of}. Link expires {data.expires_at.slice(0, 10)}.</p>
        </div>
        <a className="btn-ghost" href={`/api/v1/lender/reports/${encodeURIComponent(token)}/pdf`}>Download PDF</a>
      </header>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card"><p className="text-sm muted">Payout reliability</p><p className="text-2xl font-semibold">{(data.payout_reliability * 100).toFixed(0)}%</p></div>
        <div className="card"><p className="text-sm muted">Returns rate</p><p className="text-2xl font-semibold">{(data.returns_rate * 100).toFixed(1)}%</p></div>
        <div className="card"><p className="text-sm muted">Open payout problems</p><p className="text-2xl font-semibold">{data.open_payout_problems}</p></div>
      </div>
      <section className="card">
        <h2 className="mb-2 font-medium">Verified monthly cash</h2>
        <p className="mb-2 text-xs muted">Bank and GCash deposits matched to platform payouts.</p>
        <ul className="divide-y divide-stone-100 text-sm">
          {data.verified_months.map(([m, v]) => (
            <li key={m} className="flex justify-between py-1.5"><span>{m}</span><span className="tabular-nums">{formatPhp(v)}</span></li>
          ))}
        </ul>
      </section>
      {data.forecast_13_weeks && (
        <section className="card text-sm">
          <h2 className="font-medium">Next 13 weeks</h2>
          <p className="mt-1">
            {formatPhp(data.forecast_13_weeks.p50)} in payouts expected ({formatPhp(data.forecast_13_weeks.p10)} to {formatPhp(data.forecast_13_weeks.p90)}).
          </p>
        </section>
      )}
      <CapacityCard c={data.capacity} />
      <section className="card text-sm">
        <h2 className="mb-1 font-medium">Data sources</h2>
        <ul className="muted">{data.data_sources.map((s) => <li key={s.channel}>{s.channel}: last activity {s.last_activity ?? "none"}</li>)}</ul>
      </section>
      <footer className="space-y-1 text-xs muted">{data.notes.map((n) => <p key={n}>{n}</p>)}</footer>
    </div>
  );
}
