import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { CertificateOut, ChannelOut, TaxRowOut } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { formatPhp, parsePhp } from "../lib/money";

const STATUS: Record<TaxRowOut["status"], { label: string; style: string }> = {
  ok: { label: "2307 matches", style: "text-kita-700" },
  missing: { label: "2307 missing", style: "text-red-700 font-medium" },
  mismatch: { label: "2307 doesn't match", style: "text-amber-800 font-medium" },
  pending: { label: "Quarter still open", style: "muted" },
  no_withholding: { label: "Nothing withheld", style: "muted" },
};

export function Taxes() {
  const { me } = useAuth();
  const qc = useQueryClient();
  const summary = useQuery({ queryKey: ["taxes"], queryFn: () => api<TaxRowOut[]>("/taxes/summary") });
  const certs = useQuery({ queryKey: ["certificates"], queryFn: () => api<CertificateOut[]>("/taxes/certificates") });
  const channels = useQuery({ queryKey: ["channels"], queryFn: () => api<ChannelOut[]>("/channels") });
  const [error, setError] = useState<string | null>(null);
  const [review, setReview] = useState<CertificateOut | null>(null);

  const upload = useMutation({
    mutationFn: async ({ file, source }: { file: File; source: "upload" | "sample" }) => {
      const form = new FormData();
      form.set("file", file);
      form.set("source", source);
      return api<CertificateOut>("/taxes/certificates", { method: "POST", body: form });
    },
    onSuccess: (c) => {
      setError(null);
      setReview(c.status === "needs_review" ? c : null);
      void qc.invalidateQueries({ queryKey: ["certificates"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Upload failed."),
  });

  async function trySample() {
    const name = "2307-lazada-2026-Q3.pdf";
    const blob = await (await fetch(`/api/v1/demo/sample-certificates/${name}`, { credentials: "same-origin" })).blob();
    upload.mutate({ file: new File([blob], name, { type: "application/pdf" }), source: "sample" });
  }

  const total = (summary.data ?? []).reduce((s, r) => s + r.ledger_withheld, 0);
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold">Taxes</h1>
        <p className="mt-1 max-w-2xl text-sm muted">
          Under RR 16-2023 (in force since January 11, 2024), marketplaces withhold 1% on half of what they remit to you. Each quarter they should give you a BIR Form 2307, which you need to
          credit that tax against your income tax. Not tax advice.
        </p>
      </div>
      <div className="grid gap-4 sm:grid-cols-3">
        <div className="card">
          <p className="text-sm muted">Withheld in the last 12 months</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{formatPhp(total)}</p>
        </div>
        <div className="card">
          <p className="text-sm muted">Certificates missing</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{summary.data?.filter((r) => r.status === "missing").length ?? 0}</p>
        </div>
        <div className="card">
          <p className="text-sm muted">Certificates that don't match</p>
          <p className="mt-1 text-2xl font-semibold tabular-nums">{summary.data?.filter((r) => r.status === "mismatch").length ?? 0}</p>
        </div>
      </div>

      <section className="card overflow-x-auto p-0" aria-label="Withholding by quarter" tabIndex={0}>
        <table className="w-full text-sm">
          <thead className="border-b border-stone-200 text-left text-xs uppercase muted">
            <tr>
              <th scope="col" className="px-4 py-2">Quarter</th>
              <th scope="col" className="px-4 py-2">Platform</th>
              <th scope="col" className="px-4 py-2 text-right">Withheld (your payouts)</th>
              <th scope="col" className="px-4 py-2 text-right">On the 2307</th>
              <th scope="col" className="px-4 py-2">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-stone-100">
            {summary.data?.slice().reverse().map((r) => (
              <tr key={`${r.channel_id}-${r.period}`}>
                <td className="px-4 py-2">{r.period}</td>
                <td className="px-4 py-2">{r.channel_name}</td>
                <td className="px-4 py-2 text-right tabular-nums">{formatPhp(r.ledger_withheld)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{r.certificate_withheld == null ? "—" : formatPhp(r.certificate_withheld)}</td>
                <td className={`px-4 py-2 ${STATUS[r.status].style}`}>{STATUS[r.status].label}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="card space-y-3">
        <h2 className="font-medium">Add a 2307</h2>
        {me?.is_demo ? (
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <span className="muted">Real uploads are off in the demo. Try the Lazada Q3 certificate the demo is missing:</span>
            <button className="btn-ghost py-1" disabled={upload.isPending} onClick={() => void trySample()}>
              {upload.isPending ? "Reading…" : "Use the sample 2307"}
            </button>
          </div>
        ) : (
          <label className="btn-ghost cursor-pointer">
            Upload a 2307 (PDF)
            <input type="file" accept="application/pdf" className="sr-only" aria-label="Upload 2307"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate({ file: f, source: "upload" }); e.target.value = ""; }} />
          </label>
        )}
        {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
        {review && <ReviewForm cert={review} channels={channels.data ?? []} onDone={() => { setReview(null); void qc.invalidateQueries({ queryKey: ["taxes"] }); void qc.invalidateQueries({ queryKey: ["certificates"] }); }} />}
      </section>

      <section className="card">
        <h2 className="mb-2 font-medium">Certificates on file</h2>
        <ul className="divide-y divide-stone-100 text-sm">
          {certs.data?.map((c) => (
            <li key={c.id} className="flex flex-wrap justify-between gap-2 py-1.5">
              <span>{c.period} · {c.payor_name}</span>
              <span className="tabular-nums">{c.tax_withheld == null ? "—" : formatPhp(c.tax_withheld)} <span className="text-xs muted">· {c.status === "confirmed" ? "confirmed" : "needs review"}</span></span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

function ReviewForm({ cert, channels, onDone }: { cert: CertificateOut; channels: ChannelOut[]; onDone: () => void }) {
  const marketplaces = channels.filter((c) => ["shopee", "lazada", "tiktok"].includes(c.kind));
  const guess = marketplaces.find((c) => cert.payor_name?.toLowerCase().includes(c.kind === "tiktok" ? "tiktok" : c.kind));
  const [channelId, setChannelId] = useState(cert.channel_id ?? guess?.id ?? "");
  const [period, setPeriod] = useState(cert.period ?? "");
  const [tax, setTax] = useState(cert.tax_withheld != null ? (cert.tax_withheld / 100).toFixed(2) : "");
  const centavos = parsePhp(tax);
  const confirm = useMutation({
    mutationFn: () =>
      api<CertificateOut>(`/taxes/certificates/${cert.id}/confirm`, {
        method: "POST",
        body: JSON.stringify({
          channel_id: channelId, period, payor_name: cert.payor_name, payor_tin: cert.payor_tin, payee_tin: cert.payee_tin,
          atc: cert.atc, income_payment: cert.income_payment, tax_withheld: centavos,
        }),
      }),
    onSuccess: onDone,
  });
  const flagged = new Set(cert.extraction.needs_review ?? []);
  return (
    <div className="space-y-3 rounded-md bg-stone-50 p-3 text-sm">
      <p>
        Read by AI ({cert.route}). Check the values against the PDF before saving.
        {cert.extraction.notes?.map((n) => <span key={n} className="block text-amber-800">{n}</span>)}
      </p>
      <div className="flex flex-wrap gap-3">
        <label className="flex flex-col gap-1">Platform
          <select className="field" value={channelId} onChange={(e) => setChannelId(e.target.value)}>
            <option value="">Choose…</option>
            {marketplaces.map((c) => <option key={c.id} value={c.id}>{c.display_name}</option>)}
          </select>
        </label>
        <label className="flex flex-col gap-1">Quarter
          <input className={`field w-28 ${flagged.has("period_from") ? "ring-2 ring-amber-400" : ""}`} value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="2026-Q3" />
        </label>
        <label className="flex flex-col gap-1">Tax withheld (₱)
          <input className={`field w-36 ${flagged.has("tax_withheld") ? "ring-2 ring-amber-400" : ""}`} value={tax} onChange={(e) => setTax(e.target.value)} inputMode="decimal" />
        </label>
      </div>
      {tax && centavos === null && <p className="text-amber-800">Write the tax as an amount, like 1,234.50.</p>}
      {confirm.isError && <p role="alert" className="text-red-700">{confirm.error instanceof ApiError ? confirm.error.detail : "Couldn’t save the certificate."}</p>}
      <button className="btn-primary" disabled={!channelId || !/^\d{4}-Q[1-4]$/.test(period) || centavos === null || confirm.isPending} onClick={() => confirm.mutate()}>
        Save certificate
      </button>
    </div>
  );
}
