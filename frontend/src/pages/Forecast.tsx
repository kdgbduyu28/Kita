import { useQuery } from "@tanstack/react-query";
import { Area, CartesianGrid, ComposedChart, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api/client";
import type { CapacityOut, ForecastOut } from "../api/types";
import { CapacityCard } from "../components/CapacityCard";
import { formatPhp, formatPhpShort } from "../lib/money";

export function Forecast() {
  const fc = useQuery({ queryKey: ["forecast"], queryFn: () => api<ForecastOut>("/forecast") });
  const cap = useQuery({ queryKey: ["capacity"], queryFn: () => api<CapacityOut>("/capacity") });
  const data = fc.data?.total.map((w) => ({ week: w.week_start.slice(5), band: [w.p10, w.p90], p50: w.p50 })) ?? [];
  const sum = fc.data?.total.reduce((s, w) => s + w.p50, 0) ?? 0;
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Forecast</h1>
      <section className="card space-y-2">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="font-medium">Payouts expected in the next 13 weeks</h2>
          <span className="text-2xl font-semibold tabular-nums">{formatPhp(sum)}</span>
        </div>
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={data} margin={{ top: 8, right: 8, left: 8, bottom: 8 }}>
              <CartesianGrid vertical={false} stroke="#e7e5e4" />
              <XAxis dataKey="week" tick={{ fontSize: 11 }} />
              <YAxis tickFormatter={formatPhpShort} tick={{ fontSize: 11 }} width={64} />
              <Tooltip formatter={(v) => (Array.isArray(v) ? `${formatPhp(Number(v[0]))} to ${formatPhp(Number(v[1]))}` : formatPhp(Number(v)))} />
              <Area dataKey="band" stroke="none" fill="#0f8a4b" fillOpacity={0.15} isAnimationActive={false} name="80% range" />
              <Line dataKey="p50" stroke="#0f8a4b" strokeWidth={2} dot={false} isAnimationActive={false} name="Expected" />
            </ComposedChart>
          </ResponsiveContainer>
        </div>
        <ul className="flex flex-wrap gap-x-4 gap-y-1 text-xs muted">
          {fc.data?.channels.map((c) => (
            <li key={c.channel_name}>
              {c.channel_name}: {c.model}
              {c.mape != null ? `, backtest error ${(c.mape * 100).toFixed(0)}%` : ""}
            </li>
          ))}
        </ul>
        {fc.data && !fc.data.precomputed && <p className="text-xs muted">Showing a simple baseline; the nightly job adds the statistical model.</p>}
      </section>
      {cap.data && <CapacityCard c={cap.data} />}
    </div>
  );
}
