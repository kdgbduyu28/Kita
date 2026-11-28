import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

/** fetch mock routed by path prefix: { "/api/v1/overview": body, ... }. Records every call. */
export function routeFetch(routes: Record<string, unknown | ((url: string, init?: RequestInit) => unknown)>) {
  const fn = vi.fn(async (url: string, init?: RequestInit) => {
    const match = Object.keys(routes)
      .sort((a, b) => b.length - a.length)
      .find((k) => url.startsWith(k));
    if (!match) return new Response(JSON.stringify({ detail: "not found" }), { status: 404 });
    const value = routes[match];
    const body = typeof value === "function" ? (value as (u: string, i?: RequestInit) => unknown)(url, init) : value;
    if (body === null) return new Response(null, { status: 204 });
    return new Response(JSON.stringify(body), { status: 200 });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

export function renderApp(ui: ReactElement, route = "/") {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}
