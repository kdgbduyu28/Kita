/** Same output as the backend's format_php: "₱1,234.50", "-₱0.05". */
export function formatPhp(centavos: number): string {
  const sign = centavos < 0 ? "-" : "";
  const abs = Math.abs(centavos);
  const whole = Math.floor(abs / 100);
  const frac = abs % 100;
  return `${sign}₱${whole.toLocaleString("en-US")}.${String(frac).padStart(2, "0")}`;
}

/** Centavos from what a person types: "1,234.50", "₱1234.5". Null if it isn't an amount. */
export function parsePhp(text: string): number | null {
  const m = /^₱?\s*(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?$/.exec(text.trim());
  if (!m) return null;
  return Number(m[1].replaceAll(",", "")) * 100 + Number((m[2] ?? "").padEnd(2, "0"));
}

/** Whole pesos with no centavos, for chart axes: "₱120k". */
export function formatPhpShort(centavos: number): string {
  const pesos = centavos / 100;
  const abs = Math.abs(pesos);
  const sign = pesos < 0 ? "-" : "";
  if (abs >= 1_000_000) return `${sign}₱${(abs / 1_000_000).toFixed(1)}M`;
  if (abs >= 1_000) return `${sign}₱${Math.round(abs / 1_000)}k`;
  return `${sign}₱${Math.round(abs)}`;
}
