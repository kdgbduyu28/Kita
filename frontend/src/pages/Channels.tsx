import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { ApiError, api } from "../api/client";
import type { ChannelOut, FieldInfo, ImportOut, Mapping, SampleFile } from "../api/types";
import { useAuth } from "../auth/AuthProvider";
import { EarlierReports } from "../components/EarlierReports";
import { ImportCheck } from "../components/ImportCheck";
import { LiveConnections } from "../components/LiveConnections";
import { MappingReview } from "../components/MappingReview";
import { TikTokCard } from "../components/TikTokCard";
import { XeroCard } from "../components/XeroCard";

const MARKETPLACES = new Set(["shopee", "lazada", "tiktok"]);

export function Channels() {
  const { me } = useAuth();
  const qc = useQueryClient();
  const channels = useQuery({ queryKey: ["channels"], queryFn: () => api<ChannelOut[]>("/channels") });
  const fields = useQuery({ queryKey: ["import-fields"], queryFn: () => api<FieldInfo[]>("/imports/fields") });
  const samples = useQuery({
    queryKey: ["samples"],
    queryFn: () => api<SampleFile[]>("/demo/sample-reports"),
    enabled: !!me?.is_demo,
  });
  const [current, setCurrent] = useState<ImportOut | null>(null);
  const [error, setError] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: async ({ channelId, file, source }: { channelId: string; file: File; source: "upload" | "sample" }) => {
      const form = new FormData();
      form.set("channel_id", channelId);
      form.set("source", source);
      form.set("file", file);
      return api<ImportOut>("/imports", { method: "POST", body: form });
    },
    onSuccess: (imp) => {
      setError(null);
      setCurrent(imp);
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Upload failed."),
  });

  const confirm = useMutation({
    mutationFn: (m: Mapping) => api<ImportOut>(`/imports/${current!.id}/confirm`, { method: "POST", body: JSON.stringify(m) }),
    onSuccess: (imp) => {
      setError(null);
      setCurrent(imp);
      void qc.invalidateQueries({ queryKey: ["events"] });
      void qc.invalidateQueries({ queryKey: ["overview"] });
    },
    onError: (e) => setError(e instanceof ApiError ? e.detail : "Import failed."),
  });

  // The server writes the sample file on request, which takes about 10 seconds on the free plan.
  const sample = useMutation({
    mutationFn: async (s: SampleFile) => {
      const res = await fetch(`/api/v1/demo/sample-reports/${s.name}`, { credentials: "same-origin" });
      if (!res.ok) throw new Error(`sample file: ${res.status}`);
      return new File([await res.blob()], s.name);
    },
    onMutate: () => {
      setError(null);
      setCurrent(null);
    },
    onSuccess: (file, s) => {
      const ch = channels.data?.find((c) => c.kind === s.channel_kind);
      if (ch) upload.mutate({ channelId: ch.id, file, source: "sample" });
    },
    onError: () => setError("Couldn't get the sample file. Please try again."),
  });
  const busy = sample.isPending || upload.isPending;

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-semibold">Channels</h1>
      <div className="grid gap-4 md:grid-cols-2">
        {channels.data?.map((c) => (
          <section key={c.id} className="card flex items-center justify-between gap-3">
            <div>
              <h2 className="font-medium">{c.display_name}</h2>
              <p className="text-xs muted">{MARKETPLACES.has(c.kind) ? "Upload the settlement or income report from seller center" : "Connected live in the section below"}</p>
            </div>
            {MARKETPLACES.has(c.kind) && !me?.is_demo && (
              <label className="btn-ghost cursor-pointer">
                Upload report
                <input
                  type="file"
                  accept=".csv,.xlsx"
                  className="sr-only"
                  aria-label={`Upload ${c.display_name} report`}
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) upload.mutate({ channelId: c.id, file, source: "upload" });
                    e.target.value = "";
                  }}
                />
              </label>
            )}
          </section>
        ))}
      </div>

      {!me?.is_demo && <TikTokCard />}
      {!me?.is_demo && <LiveConnections />}
      {!me?.is_demo && <XeroCard channels={channels.data ?? []} />}

      {me?.is_demo && samples.data && (
        <section className="card">
          <h2 className="font-medium">Try a sample file</h2>
          <p className="text-xs muted">Synthetic reports for Lakbay Bags. Real uploads are switched off in the demo.</p>
          <ul className="mt-2 space-y-1 text-sm">
            {samples.data.map((s) => (
              <li key={s.name} className="flex items-center justify-between gap-3">
                <span>{s.description}</span>
                <button className="btn-ghost py-1" disabled={busy} onClick={() => sample.mutate(s)}>
                  Use this file
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      {error && <p role="alert" className="text-sm text-red-700">{error}</p>}
      <p role="status" className="muted">
        {sample.isPending ? "Preparing the sample file… this can take 10 seconds or so." : upload.isPending ? "Reading your file…" : ""}
      </p>

      {current && (
        <section className="card space-y-3">
          <h2 className="font-medium">
            {current.filename} <span className="text-xs muted">· {current.rows_total} rows</span>
          </h2>
          {current.duplicate && <p className="text-sm muted">You've uploaded this exact file before.</p>}
          {current.status === "imported" ? (
            <div className="space-y-2 text-sm">
              <p>
                Imported {current.rows_imported} rows
                {current.already_present ? `; ${current.already_present} amounts were already in your ledger` : ""}.
                {current.rows_rejected > 0 && ` ${current.rows_rejected} rows were left out:`}
              </p>
              <RejectedRows imp={current} />
              {current.duplicate && <ImportCheck key={current.id} importId={current.id} />}
            </div>
          ) : (
            <>
              {current.error && <p role="alert" className="text-sm text-red-700">{current.error}</p>}
              <RejectedRows imp={current} />
              {current.mapping && (
                <MappingReview key={current.id} imp={current} fields={fields.data ?? []} busy={confirm.isPending} onConfirm={(m) => confirm.mutate(m)} />
              )}
            </>
          )}
        </section>
      )}

      {!me?.is_demo && <EarlierReports channels={channels.data ?? []} />}
    </div>
  );
}

function RejectedRows({ imp }: { imp: ImportOut }) {
  if (imp.rejected.length === 0) return null;
  const more = imp.rows_rejected - imp.rejected.length;
  return (
    <ul className="list-disc pl-5 text-sm text-red-700">
      {imp.rejected.map((r) => (
        <li key={r.row}>
          Row {r.row} ({r.order}): {r.reason}
        </li>
      ))}
      {more > 0 && <li>And {more} more</li>}
    </ul>
  );
}
