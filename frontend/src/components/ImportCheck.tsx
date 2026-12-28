import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "../api/client";
import type { RepairOut, RowIssue } from "../api/types";
import { formatPhp } from "../lib/money";

const rows = (n: number) => `${n} ${n === 1 ? "row" : "rows"}`;

/** Compares an earlier import with the ledger, and adds the rows it lost once the seller agrees. */
export function ImportCheck({ importId }: { importId: string }) {
  const qc = useQueryClient();
  const check = useQuery({
    queryKey: ["import-check", importId],
    queryFn: () => api<RepairOut>(`/imports/${importId}/repair`),
    gcTime: 0, // the ledger may have changed since the last look
    refetchOnWindowFocus: false, // the numbers must not change while the seller decides
  });
  const repair = useMutation({
    mutationFn: (planId: string) =>
      api<RepairOut>(`/imports/${importId}/repair`, { method: "POST", body: JSON.stringify({ plan_id: planId }) }),
    onSuccess: () => {
      for (const key of ["events", "overview", "order", "taxes", "forecast", "capacity"]) {
        void qc.invalidateQueries({ queryKey: [key] });
      }
    },
    onError: (e) => {
      if (e instanceof ApiError && e.status === 409) void check.refetch();
    },
  });

  if (check.isPending) return <p role="status" className="muted">Checking this report against your ledger…</p>;
  if (check.isError) {
    return (
      <p role="alert" className="text-red-700">
        {check.error instanceof ApiError ? `Couldn't check this report: ${check.error.detail}` : "Couldn't check this report."}
      </p>
    );
  }

  const done = repair.data;
  const r = done ?? check.data;
  return (
    <div className="space-y-2">
      <p role="status">
        {done?.applied ? (
          <>
            Added what was missing from {rows(r.rows_missing)}. Your ledger total changed by {formatPhp(r.change)}. Run
            reconciliation on the Exceptions page to check your payouts again.
          </>
        ) : r.rows_missing > 0 ? (
          <>
            {rows(r.rows_missing)} of this report {r.rows_missing === 1 ? "is" : "are"} missing from your ledger, in full or in
            part. {r.rows_present} {r.rows_present === 1 ? "is" : "are"} already there.
          </>
        ) : r.rows_conflicting > 0 || r.rows_left_out > 0 ? (
          <>Nothing can be added. {rows(r.rows_present)} of this report {r.rows_present === 1 ? "is" : "are"} already in your ledger.</>
        ) : (
          <>Every row of this report is in your ledger. There is nothing to add.</>
        )}
      </p>

      {!done?.applied && r.rows_missing > 0 && (
        <>
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <caption className="sr-only">Rows missing from your ledger</caption>
              <thead className="text-left text-xs uppercase muted">
                <tr>
                  <th scope="col" className="py-1 pr-3">Row</th>
                  <th scope="col" className="py-1 pr-3">Order</th>
                  <th scope="col" className="py-1 pr-3">Settled</th>
                  <th scope="col" className="py-1 text-right">Amount to add</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-stone-100">
                {r.missing.map((m) => (
                  <tr key={m.row}>
                    <td className="py-1 pr-3 tabular-nums">{m.row}</td>
                    <td className="py-1 pr-3">{m.order}</td>
                    <td className="py-1 pr-3 tabular-nums">{m.settled_on}</td>
                    <td className="py-1 text-right tabular-nums">{formatPhp(m.amount)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {r.rows_missing > r.missing.length && <p className="muted">And {r.rows_missing - r.missing.length} more</p>}
          <p>
            Change to your ledger total: <strong className="tabular-nums">{formatPhp(r.change)}</strong>. Nothing already in your
            ledger is changed or removed.
          </p>
        </>
      )}

      <Issues
        title={`${rows(r.rows_conflicting)} left alone, because Kita can't be sure your ledger doesn't already count them:`}
        items={r.conflicts}
        total={r.rows_conflicting}
      />
      <Issues title={`${rows(r.rows_left_out)} in the file couldn't be used:`} items={r.left_out} total={r.rows_left_out} />

      {repair.isError && (
        <p role="alert" className="text-red-700">
          {repair.error instanceof ApiError ? repair.error.detail : "The rows couldn't be added."}
        </p>
      )}
      {!done?.applied && r.rows_missing > 0 && (
        <button className="btn-primary" disabled={repair.isPending || check.isFetching} onClick={() => repair.mutate(r.plan_id)}>
          {repair.isPending ? "Adding…" : `Add ${rows(r.rows_missing)}`}
        </button>
      )}
    </div>
  );
}

function Issues({ title, items, total }: { title: string; items: RowIssue[]; total: number }) {
  if (total === 0) return null;
  return (
    <div>
      <p className="text-amber-800">{title}</p>
      <ul className="list-disc pl-5">
        {items.map((i) => (
          <li key={i.row}>
            Row {i.row} ({i.order}): {i.reason}
          </li>
        ))}
        {total > items.length && <li>And {total - items.length} more</li>}
      </ul>
    </div>
  );
}
