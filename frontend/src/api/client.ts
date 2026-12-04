/** Minimal typed fetch wrapper for the GeoHeat API.
 *
 * In development requests go to the Vite server and are proxied to FastAPI
 * (see vite.config.ts). For a deployed frontend set VITE_API_URL to the API's
 * origin, e.g. https://api.example.org. */

const API_BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

export class ApiError extends Error {
  constructor(
    public status: number,
    public code: string,
    message: string,
    public details?: unknown,
    public requestId?: string | null,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

let tokenProvider: () => string | null = () => null;
let onUnauthorized: () => void = () => {};

/** Called by the auth provider so every request carries the current token. */
export function configureAuth(getToken: () => string | null, handle401: () => void) {
  tokenProvider = getToken;
  onUnauthorized = handle401;
}

type Query = Record<string, string | number | boolean | undefined | null | (string | number)[]>;

export function buildUrl(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [k, v] of Object.entries(query ?? {})) {
    if (v === undefined || v === null || v === "") continue;
    if (Array.isArray(v)) v.forEach((item) => params.append(k, String(item)));
    else params.append(k, String(v));
  }
  const qs = params.toString();
  return `${API_BASE}${path}${qs ? `?${qs}` : ""}`;
}

async function toApiError(res: Response): Promise<ApiError> {
  let body: { error?: { code?: string; message?: string; details?: unknown; request_id?: string } } = {};
  try {
    body = await res.json();
  } catch {
    /* non-JSON error (e.g. proxy down) */
  }
  const e = body.error ?? {};
  const fallback = res.status === 0 || res.status >= 502 ? "The API is not reachable. Is the backend running?" : res.statusText;
  return new ApiError(res.status, e.code ?? "http_error", e.message ?? fallback, e.details, e.request_id);
}

export async function request<T>(
  path: string,
  init: RequestInit & { query?: Query; raw?: boolean } = {},
): Promise<T> {
  const { query, raw, headers, ...rest } = init;
  const token = tokenProvider();
  let res: Response;
  try {
    res = await fetch(buildUrl(path, query), {
      ...rest,
      headers: { Accept: "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}), ...headers },
    });
  } catch (err) {
    if ((err as Error).name === "AbortError") throw err;
    throw new ApiError(0, "network_error", "The API is not reachable. Is the backend running on port 8000?");
  }
  if (res.status === 401 && token) onUnauthorized();
  if (!res.ok) throw await toApiError(res);
  if (raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const api = {
  get: <T>(path: string, query?: Query, signal?: AbortSignal) => request<T>(path, { query, signal }),
  post: <T>(path: string, body: unknown) =>
    request<T>(path, { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } }),
  postForm: <T>(path: string, form: Record<string, string>) =>
    request<T>(path, {
      method: "POST",
      body: new URLSearchParams(form),
      headers: { "Content-Type": "application/x-www-form-urlencoded" },
    }),
  blob: async (path: string) => (await request<Response>(path, { raw: true })).blob(),
};
