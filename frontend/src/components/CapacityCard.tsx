import type { CapacityOut } from "../api/types";
import { formatPhp } from "../lib/money";

export function CapacityCard({ c }: { c: CapacityOut }) {
  return (
    <section className="card space-y-3">
      <div>
        <h2 className="font-medium">Borrowing capacity</h2>
        <p className="text-xs muted">{c.disclaimer}</p>
      </div>
      {!c.enough_history ? (
        <p className="text-sm muted">Kita needs at least three months of deposits matched to payouts to estimate this.</p>
      ) : (
        <>
          <p className="text-3xl font-semibold tabular-nums">{formatPhp(c.capacity)}</p>
          <table className="w-full text-sm">
            <tbody className="divide-y divide-stone-100">
              {c.lines.map((l) => (
                <tr key={l.label}>
                  <td className="py-1.5 pr-3 font-medium">{l.label}</td>
                  <td className="py-1.5 pr-3 tabular-nums">{l.value}</td>
                  <td className="py-1.5 text-xs muted">{l.explanation}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}
