import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { vi } from "vitest";

import { AuthProvider } from "../auth/AuthContext";

/** Route table: "GET /api/cities/835" → JSON body (or [status, body]). Query strings are ignored
 *  unless the key includes "?". Unknown routes return 404 so missing mocks fail visibly. */
export type Routes = Record<string, unknown | [number, unknown] | (() => unknown)>;

export function mockFetch(routes: Routes) {
  const calls: { method: string; url: string; init?: RequestInit }[] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init?.method ?? "GET").toUpperCase();
    calls.push({ method, url: url.pathname + url.search, init });
    const exact = routes[`${method} ${url.pathname}${url.search}`];
    let hit = exact !== undefined ? exact : routes[`${method} ${url.pathname}`];
    if (typeof hit === "function") hit = (hit as () => unknown)();
    if (hit === undefined)
      return new Response(JSON.stringify({ error: { code: "not_found", message: `No mock for ${method} ${url.pathname}` } }), { status: 404 });
    const [status, body] = Array.isArray(hit) && typeof hit[0] === "number" && hit.length === 2 ? (hit as [number, unknown]) : [200, hit];
    return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return { fn, calls };
}

export function renderWithProviders(ui: ReactElement) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>{ui}</AuthProvider>
    </QueryClientProvider>,
  );
}
