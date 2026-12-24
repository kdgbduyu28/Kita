import { useQueryClient, type Query } from "@tanstack/react-query";
import { useCallback, useEffect, useState, useSyncExternalStore } from "react";
import { ServerWakingError } from "../api/client";

const SLOW_AFTER_MS = 4_000;
const isWaking = (q: Query) =>
  q.isActive() && (q.state.error instanceof ServerWakingError || q.state.fetchFailureReason instanceof ServerWakingError);

function useServerState(): "ok" | "waking" | "gave-up" {
  const cache = useQueryClient().getQueryCache();
  const subscribe = useCallback((onChange: () => void) => cache.subscribe(onChange), [cache]);
  return useSyncExternalStore(subscribe, () => {
    const waking = cache.getAll().filter(isWaking);
    if (waking.length === 0) return "ok";
    return waking.some((q) => q.state.fetchStatus !== "idle") ? "waking" : "gave-up";
  });
}

/** Full page, before we know who is signed in. */
export function StartupScreen({ failed, onRetry }: { failed: boolean; onRetry: () => void }) {
  const waking = useServerState() !== "ok";
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const timer = setTimeout(() => setSlow(true), SLOW_AFTER_MS);
    return () => clearTimeout(timer);
  }, []);

  if (!failed && !waking && !slow) return <main className="p-8 muted">Loading…</main>;
  return (
    <main className="flex min-h-screen items-center justify-center px-4">
      <div className="card w-full max-w-sm space-y-3">
        <h1 className="text-xl font-semibold">{failed ? "Couldn’t reach the server" : "The server is waking up"}</h1>
        <p role="status" className="text-sm text-stone-600">
          {failed
            ? "It may still be waking up, or you may be offline. Your data is safe."
            : "Kita runs on a free server that sleeps when nobody is using it. This can take a minute or two; the page opens by itself."}
        </p>
        {failed && (
          <button className="btn-primary" onClick={onRetry}>
            Try again
          </button>
        )}
      </div>
    </main>
  );
}

/** A banner for when the server falls asleep while the app is open. */
export function ServerBanner() {
  const qc = useQueryClient();
  const state = useServerState();
  return (
    <div role="status">
      {state !== "ok" && (
        <div className="flex flex-wrap items-center justify-center gap-3 bg-amber-100 px-4 py-2 text-sm text-amber-900">
          <span>
            {state === "waking" ? "The server is waking up. Trying again by itself; this can take a minute or two." : "The server is still waking up."}
          </span>
          {state === "gave-up" && (
            <button className="font-medium underline" onClick={() => void qc.refetchQueries({ predicate: isWaking })}>
              Try again
            </button>
          )}
        </div>
      )}
    </div>
  );
}
