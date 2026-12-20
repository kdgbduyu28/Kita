import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { WeeklyOut } from "../api/types";
import { formatPhp } from "../lib/money";

const problems = (n: number) => `${n} ${n === 1 ? "problem" : "problems"}`;

/** The last seven days in pesos, and the 2307s to ask for. Hidden if it can't load: the list below still works. */
export function WeeklySummary() {
  const [copied, setCopied] = useState<"yes" | "no" | null>(null);
  // Under "exceptions", so resolving one refreshes this too.
  const { data } = useQuery({ queryKey: ["exceptions", "weekly"], queryFn: () => api<WeeklyOut>("/exceptions/weekly") });
  if (!data) return null;

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(data.text);
      setCopied("yes");
    } catch {
      setCopied("no");
    }
  };

  return (
    <section className="card space-y-3" aria-label="This week">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-medium">This week</h2>
        <button className="btn-ghost py-1" onClick={() => void copy()}>
          {copied === "yes" ? "Copied" : copied === "no" ? "Couldn't copy" : "Copy as text"}
        </button>
      </div>
      <dl className="grid gap-3 sm:grid-cols-3">
        <Figure label="Still to recover" amount={data.open_amount} count={data.open_count} />
        <Figure label="Found" amount={data.new_amount} count={data.new_count} />
        <Figure label="Settled" amount={data.settled_amount} count={data.settled_count} />
      </dl>
      {data.missing_2307s.length > 0 && (
        <div className="rounded-md bg-amber-50 p-3 text-sm text-amber-900">
          <p className="font-medium">BIR 2307s to ask for</p>
          <ul className="mt-1 space-y-1">
            {data.missing_2307s.map((m) => (
              <li key={`${m.channel}-${m.period}`}>
                {m.channel}, {m.period}: {formatPhp(m.withheld)} withheld, quarter ended {m.days_since_quarter_end} days ago
              </li>
            ))}
          </ul>
          <Link to="/taxes" className="mt-1 inline-block underline">
            Upload one you have
          </Link>
        </div>
      )}
    </section>
  );
}

function Figure({ label, amount, count }: { label: string; amount: number; count: number }) {
  return (
    <div>
      <dt className="text-sm muted">{label}</dt>
      <dd className="text-xl font-semibold tabular-nums">{formatPhp(amount)}</dd>
      <dd className="text-xs muted">{problems(count)}</dd>
    </div>
  );
}
