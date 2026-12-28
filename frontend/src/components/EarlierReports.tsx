import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { ChannelOut, EarlierImportOut } from "../api/types";
import { ImportCheck } from "./ImportCheck";

const LIMIT = 200; // the most the server lists
const day = new Intl.DateTimeFormat("en-PH", { dateStyle: "medium", timeZone: "Asia/Manila" });

/** Reports already imported, each of which can be checked against the ledger. */
export function EarlierReports({ channels }: { channels: ChannelOut[] }) {
  const [open, setOpen] = useState(false);
  const [checking, setChecking] = useState<string | null>(null);
  const reports = useQuery({
    queryKey: ["earlier-imports"],
    queryFn: () => api<EarlierImportOut[]>("/imports/earlier"),
    enabled: open,
    staleTime: 0,
  });

  return (
    <section className="card space-y-3 text-sm">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="font-medium">Check earlier reports</h2>
          <p className="text-xs muted">
            Older versions of Kita could miss rows when one order had several. Compare a report with your ledger to see if any are missing.
          </p>
        </div>
        <button className="btn-ghost py-1" aria-expanded={open} onClick={() => setOpen(!open)}>
          {open ? "Hide reports" : "Show reports"}
        </button>
      </div>
      {open && reports.isPending && <p role="status" className="muted">Loading your reports…</p>}
      {open && reports.isError && (
        <p role="alert" className="text-red-700">
          {reports.error instanceof ApiError ? reports.error.detail : "Couldn't load your reports."}
        </p>
      )}
      {open && reports.data?.length === 0 && <p className="muted">You haven't imported any reports yet.</p>}
      {open && !!reports.data?.length && (
        <ul className="divide-y divide-stone-100">
          {reports.data.map((r) => (
            <li key={r.id} className="space-y-2 py-2">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <span>
                  {r.filename}{" "}
                  <span className="text-xs muted">
                    · {channels.find((c) => c.id === r.channel_id)?.display_name} · {r.rows_total} rows · uploaded {day.format(new Date(r.created_at))}
                  </span>
                </span>
                <button
                  className="btn-ghost py-1"
                  aria-label={checking === r.id ? `Close the check of ${r.filename}` : `Check ${r.filename}`}
                  aria-expanded={checking === r.id}
                  onClick={() => setChecking(checking === r.id ? null : r.id)}
                >
                  {checking === r.id ? "Close" : "Check"}
                </button>
              </div>
              {checking === r.id && <ImportCheck importId={r.id} />}
            </li>
          ))}
        </ul>
      )}
      {open && reports.data?.length === LIMIT && (
        <p className="muted">These are your latest {LIMIT} reports. To check an older one, upload it again.</p>
      )}
    </section>
  );
}
