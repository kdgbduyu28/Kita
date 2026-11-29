import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { OverviewOut } from "../api/types";
import { formatPhp, formatPhpShort } from "../lib/money";
import { toWaterfallSteps } from "./waterfallSteps";

const COLORS = { total: "#0f8a4b", down: "#dc6b4a", up: "#5b8def" };

export function Waterfall({ overview }: { overview: OverviewOut }) {
  const data = toWaterfallSteps(overview).map((s) => ({
    ...s,
    base: Math.min(s.start, s.end),
    size: Math.abs(s.end - s.start),
    change: s.end - s.start,
  }));
  return (
    <div className="h-80" role="img" aria-label="Waterfall from gross sales to net">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart data={data} margin={{ top: 8, right: 8, left: 8, bottom: 8 }}>
          <CartesianGrid vertical={false} stroke="#e7e5e4" />
          <XAxis dataKey="label" tick={{ fontSize: 11 }} interval={0} angle={-20} textAnchor="end" height={50} />
          <YAxis tickFormatter={formatPhpShort} tick={{ fontSize: 11 }} width={64} />
          <Tooltip
            formatter={(_v, _n, item) => {
              const p = item.payload as (typeof data)[number];
              return [formatPhp(p.kind === "total" ? p.end : p.change), p.label];
            }}
            labelFormatter={() => ""}
          />
          <Bar dataKey="base" stackId="w" fill="transparent" isAnimationActive={false} />
          <Bar dataKey="size" stackId="w" isAnimationActive={false}>
            {data.map((d) => (
              <Cell key={d.label} fill={COLORS[d.kind]} />
            ))}
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
