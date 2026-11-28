function shift(month: string, delta: number): string {
  const [y, m] = month.split("-").map(Number);
  const d = new Date(Date.UTC(y, m - 1 + delta, 1));
  return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
}

export function monthLabel(month: string): string {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-PH", { month: "long", year: "numeric", timeZone: "UTC" });
}

export function MonthPicker({ value, onChange, max }: { value: string; onChange: (m: string) => void; max?: string | null }) {
  const next = shift(value, 1);
  return (
    <div className="flex items-center gap-2">
      <button className="btn-ghost px-2 py-1" aria-label="Previous month" onClick={() => onChange(shift(value, -1))}>
        ‹
      </button>
      <span className="min-w-36 text-center font-medium">{monthLabel(value)}</span>
      <button
        className="btn-ghost px-2 py-1"
        aria-label="Next month"
        disabled={!!max && next > max}
        onClick={() => onChange(next)}
      >
        ›
      </button>
    </div>
  );
}
