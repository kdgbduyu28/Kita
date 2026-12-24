export class ApiError extends Error {
  constructor(public status: number, public detail: string) {
    super(detail);
  }
}

/** The free API sleeps when idle. Until it's up, Render's edge answers 429 or 502 itself, or holds the request. */
export class ServerWakingError extends ApiError {
  constructor(status: number, public retryAfterSeconds?: number) {
    super(status, "The server is waking up. This can take a minute or two; please try again shortly.");
  }
}

const GATEWAY_STATUSES = [429, 502, 503, 504];
const READ_TIMEOUT_MS = 75_000;

/** Reads give up after a while. Writes don't: one that timed out may still have gone through. */
async function send(url: string, init: RequestInit): Promise<Response> {
  if (init.method !== "GET" || init.signal) return fetch(url, init);
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), READ_TIMEOUT_MS);
  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (e) {
    if (controller.signal.aborted) throw new ServerWakingError(504);
    throw e;
  } finally {
    clearTimeout(timer);
  }
}

function readCookie(name: string): string | undefined {
  return document.cookie
    .split("; ")
    .find((c) => c.startsWith(`${name}=`))
    ?.slice(name.length + 1);
}

/** Calls /api/v1 on our own origin. Sends the CSRF token on writes. */
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  const method = (init.method ?? "GET").toUpperCase();
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (method !== "GET" && method !== "HEAD") {
    const csrf = readCookie("kita_csrf");
    if (csrf) headers.set("X-CSRF-Token", decodeURIComponent(csrf));
  }
  const claudeKey = sessionStorage.getItem("kita_claude_key");
  if (claudeKey && method === "POST") headers.set("X-Claude-Key", claudeKey);
  const res = await send(`/api/v1${path}`, { ...init, method, headers, credentials: "same-origin" });
  if (res.status === 204) return undefined as T;
  const body = await res.json().catch(() => ({}));
  // Kita's own errors always carry a detail; a gateway's don't.
  if (GATEWAY_STATUSES.includes(res.status) && body?.detail === undefined) {
    throw new ServerWakingError(res.status, Number(res.headers.get("Retry-After")) || undefined);
  }
  if (!res.ok) throw new ApiError(res.status, typeof body.detail === "string" ? body.detail : res.statusText);
  return body as T;
}

export function query(params: Record<string, string | string[] | undefined | null>): string {
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v == null || v === "") continue;
    for (const item of Array.isArray(v) ? v : [v]) q.append(k, item);
  }
  const s = q.toString();
  return s ? `?${s}` : "";
}
