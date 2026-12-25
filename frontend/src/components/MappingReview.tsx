import { useState } from "react";
import type { FieldInfo, ImportOut, Mapping } from "../api/types";

const METHOD_LABEL: Record<Mapping["method"], string> = {
  known: "Known layout",
  rules: "Matched by rules",
  llm: "Mapped by AI",
};

function Confidence({ value, low }: { value: number; low: boolean }) {
  const pct = Math.round(value * 100);
  return (
    <span className={`rounded px-1.5 py-0.5 text-xs tabular-nums ${low ? "bg-amber-100 text-amber-800" : "bg-kita-50 text-kita-700"}`}>
      {pct}%
    </span>
  );
}

export function MappingReview({
  imp,
  fields,
  busy,
  onConfirm,
}: {
  imp: ImportOut;
  fields: FieldInfo[];
  busy: boolean;
  onConfirm: (m: Mapping) => void;
}) {
  const [mapping, setMapping] = useState<Mapping>(imp.mapping!);
  const low = new Set(imp.low_confidence);

  function update(field: string, patch: { source?: string | null; negate?: boolean }) {
    setMapping((m) => ({
      ...m,
      columns: m.columns.map((c) => (c.field === field ? { ...c, ...patch, confidence: patch.source !== undefined ? 1 : c.confidence } : c)),
    }));
  }

  return (
    <div className="space-y-3">
      <p className="text-sm">
        <span className="font-medium">{METHOD_LABEL[mapping.method]}</span>
        {mapping.route && <span className="muted"> · {mapping.route}</span>}
        {imp.low_confidence.length > 0 && (
          <span className="ml-2 text-amber-800">Check the highlighted rows before importing.</span>
        )}
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase muted">
            <tr>
              <th className="py-1 pr-3">Kita field</th>
              <th className="py-1 pr-3">Column in your file</th>
              <th className="py-1 pr-3">Shown as positive?</th>
              <th className="py-1">Confidence</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {mapping.columns.map((c) => {
              const info = fields.find((f) => f.field === c.field);
              const isLow = low.has(c.field);
              return (
                <tr key={c.field} className={isLow ? "bg-amber-50" : ""}>
                  <td className="py-1.5 pr-3">
                    <div className="font-medium">{c.field.replaceAll("_", " ")}</div>
                    {info && <div className="text-xs muted">{info.help}</div>}
                  </td>
                  <td className="py-1.5 pr-3">
                    <select
                      aria-label={`Column for ${c.field}`}
                      className="field"
                      value={c.source ?? ""}
                      onChange={(e) => update(c.field, { source: e.target.value || null })}
                    >
                      <option value="">— not in this file —</option>
                      {imp.headers.map((h) => (
                        <option key={h} value={h}>
                          {h}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="py-1.5 pr-3">
                    <input
                      type="checkbox"
                      aria-label={`Negate ${c.field}`}
                      checked={c.negate}
                      onChange={(e) => update(c.field, { negate: e.target.checked })}
                    />
                  </td>
                  <td className="py-1.5">{c.source ? <Confidence value={c.confidence} low={isLow} /> : <span className="muted">—</span>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {low.has("settled_on") && (
        <p className="text-sm text-amber-800">
          Check the date format against your file: %d is the day, %m the month and %Y the year, so 11/05/2026 can be 11 May (%d/%m/%Y) or November 5 (%m/%d/%Y).
        </p>
      )}
      <label className="flex items-center gap-2 text-sm">
        Date format
        <input className="field w-40" value={mapping.date_format} onChange={(e) => setMapping({ ...mapping, date_format: e.target.value })} />
      </label>
      <button className="btn-primary" disabled={busy} onClick={() => onConfirm(mapping)}>
        {busy ? "Importing…" : `Import ${imp.rows_total} rows`}
      </button>
    </div>
  );
}
