import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError, api } from "../api/client";
import type { TikTokStatus } from "../api/types";

const RESULTS: Record<string, string> = {
  connected: "TikTok Shop is connected. The first sync has started.",
  cancelled: "TikTok Shop wasn't connected: the authorization was cancelled.",
  account: "TikTok Shop wasn't connected: authorize with the shop's main seller account.",
  scope: "TikTok Shop wasn't connected: the app needs permission to read Finance Information.",
  shop: "TikTok Shop wasn't connected: authorize exactly one Philippine shop.",
  othershop: "This Kita account already holds another TikTok shop's records, so this shop wasn't connected.",
  failed: "Connecting TikTok Shop didn't work. Try again.",
};

/** Renders nothing until the server has a TikTok app configured (or a shop is still connected). */
export function TikTokCard() {
  const qc = useQueryClient();
  const [params] = useSearchParams();
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const status = useQuery({ queryKey: ["tiktok"], queryFn: () => api<TikTokStatus>("/tiktok/status"), refetchInterval: 15_000 });
  const fail = (e: unknown) => setError(e instanceof ApiError ? e.detail : "TikTok Shop didn't answer.");

  const connect = useMutation({
    mutationFn: () => api<{ url: string }>("/tiktok/connect"),
    onSuccess: (r) => (window.location.href = r.url),
    onError: fail,
  });
  const disconnect = useMutation({
    mutationFn: () => api<TikTokStatus>("/tiktok/disconnect", { method: "POST" }),
    onSuccess: (s) => {
      setConfirming(false);
      setError(null);
      qc.setQueryData(["tiktok"], s);
      void qc.invalidateQueries({ queryKey: ["channel-health"] });
    },
    onError: fail,
  });

  const s = status.data;
  if (!s || (!s.available && !s.connected)) return null;
  const result = params.get("tiktok");
  const state = !s.connected
    ? "Not connected"
    : s.needs_reconnect
      ? "Reconnect needed. Your records are safe; new settlements will arrive once you reconnect."
      : s.last_error
        ? "The last sync failed. Kita will try again by itself."
        : s.last_synced_at
          ? `Connected. Synced ${new Date(s.last_synced_at).toLocaleString()}`
          : "Connected. Waiting for the first sync";

  return (
    <section className="card space-y-3 text-sm" aria-labelledby="tiktok-heading">
      <div>
        <h2 id="tiktok-heading" className="font-medium">TikTok Shop, live</h2>
        <p className="text-xs muted">
          Kita reads your shop's settlements and never moves money. Reports you already uploaded are matched, not counted twice.
        </p>
      </div>
      {result && RESULTS[result] && (
        <p role="status" className={result === "connected" ? "" : "text-red-700"}>{RESULTS[result]}</p>
      )}
      <p role="status" className={s.connected && (s.needs_reconnect || s.last_error) ? "text-red-700" : "muted"}>{state}</p>
      <div className="flex flex-wrap items-center gap-3">
        {s.available && (!s.connected || s.needs_reconnect) && (
          <button className="btn-primary" disabled={connect.isPending} onClick={() => connect.mutate()}>
            {s.connected ? "Reconnect TikTok Shop" : "Connect TikTok Shop"}
          </button>
        )}
        {s.connected && !confirming && (
          <button className="btn-ghost" onClick={() => setConfirming(true)}>Disconnect TikTok Shop</button>
        )}
      </div>
      {s.connected && confirming && (
        <div role="group" aria-label="Confirm disconnecting TikTok Shop" className="space-y-2">
          <p>Stop syncing? Your ledger stays. To withdraw the app's access as well, remove it in TikTok Shop Seller Center.</p>
          <div className="flex flex-wrap gap-3">
            <button className="btn-primary" autoFocus disabled={disconnect.isPending} onClick={() => disconnect.mutate()}>Yes, disconnect</button>
            <button className="btn-ghost" onClick={() => setConfirming(false)}>Keep it connected</button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="text-red-700">{error}</p>}
    </section>
  );
}
