import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, ServerWakingError, api, query } from "./client";

afterEach(() => {
  vi.restoreAllMocks();
  document.cookie = "kita_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

function mockFetch(status = 200, body: unknown = {}) {
  const fn = vi.fn().mockResolvedValue(new Response(status === 204 ? null : JSON.stringify(body), { status }));
  vi.stubGlobal("fetch", fn);
  return fn;
}

describe("api", () => {
  it("sends the CSRF token on POST but not on GET", async () => {
    document.cookie = "kita_csrf=tok123";
    const fetchMock = mockFetch(204);
    await api("/auth/logout", { method: "POST" });
    expect((fetchMock.mock.calls[0][1].headers as Headers).get("X-CSRF-Token")).toBe("tok123");
    const getMock = mockFetch(200, {});
    await api("/overview");
    expect((getMock.mock.calls[0][1].headers as Headers).get("X-CSRF-Token")).toBeNull();
  });

  it("throws ApiError with the detail", async () => {
    mockFetch(401, { detail: "not signed in" });
    await expect(api("/auth/me")).rejects.toEqual(new ApiError(401, "not signed in"));
  });

  it("tells a waking server from Kita's own 429 and 503", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("Bad Gateway", { status: 429, headers: { "Retry-After": "30" } })));
    await expect(api("/overview")).rejects.toMatchObject({ status: 429, retryAfterSeconds: 30 });
    mockFetch(503, { detail: "demo not seeded" });
    const own = await api("/auth/demo", { method: "POST" }).catch((e: unknown) => e);
    expect(own).toBeInstanceOf(ApiError);
    expect(own).not.toBeInstanceOf(ServerWakingError);
  });

  it("builds query strings with repeated keys", () => {
    expect(query({ type: ["sale", "refund"], cursor: null, limit: "50" })).toBe("?type=sale&type=refund&limit=50");
  });
});
