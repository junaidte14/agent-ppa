import { clearTokens, readTokens, writeTokens } from "./tokenStore";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly retryAfterSeconds: number | null;
  readonly responseBody: unknown;
  constructor(message: string, status: number, retryAfterSeconds: number | null = null, responseBody: unknown = null) {
    super(message); this.name = "ApiError"; this.status = status; this.retryAfterSeconds = retryAfterSeconds; this.responseBody = responseBody;
  }
  get isRateLimited() { return this.status === 429; }
  get isRetryable() { return this.status === 429 || this.status >= 500; }
}

function extractErrorMessage(body: unknown): string | null {
  if (!body || typeof body !== "object") return typeof body === "string" ? body : null;
  const data = body as Record<string, unknown>;
  if (typeof data.detail === "string") return data.detail;
  if (typeof data.message === "string") return data.message;
  if (Array.isArray(data.detail)) return data.detail.map((item) => typeof item === "object" && item && "msg" in item ? String((item as {msg: unknown}).msg) : "").filter(Boolean).join("; ") || null;
  if (data.detail && typeof data.detail === "object" && "message" in data.detail && typeof (data.detail as Record<string, unknown>).message === "string") return (data.detail as Record<string, string>).message;
  return null;
}
function parseRetryAfter(value: string | null): number | null {
  if (!value) return null;
  const seconds = Number(value);
  if (Number.isFinite(seconds) && seconds >= 0) return seconds;
  const date = Date.parse(value);
  return Number.isNaN(date) ? null : Math.max(0, Math.ceil((date - Date.now()) / 1000));
}
async function decodeResponse<T>(response: Response): Promise<T> {
  if (response.status === 204) return undefined as T;
  const text = await response.text();
  if (!text) return undefined as T;
  try { return JSON.parse(text) as T; } catch { return text as T; }
}
let refreshPromise: Promise<string | null> | null = null;
async function refreshAccessToken(): Promise<string | null> {
  const tokens = readTokens();
  if (!tokens?.refreshToken) return null;
  if (!refreshPromise) {
    refreshPromise = (async () => {
      try {
        const response = await fetch(`${API_BASE_URL}/api/auth/refresh`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ refresh_token: tokens.refreshToken }),
        });
        if (!response.ok) { clearTokens(); return null; }
        const result = await decodeResponse<{access_token: string; refresh_token: string}>(response);
        if (!result?.access_token || !result?.refresh_token) { clearTokens(); return null; }
        writeTokens({ accessToken: result.access_token, refreshToken: result.refresh_token });
        return result.access_token;
      } catch { clearTokens(); return null; }
    })().finally(() => { refreshPromise = null; });
  }
  return refreshPromise;
}
async function request<T>(path: string, options: RequestInit = {}, allowRefresh = true): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  const token = readTokens()?.accessToken;
  if (token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${token}`);
  let response: Response;
  try { response = await fetch(`${API_BASE_URL}${path}`, { ...options, headers }); }
  catch { throw new ApiError("Cannot connect to the PPA backend. Check that the API server is running.", 0); }
  if (response.status === 401 && allowRefresh && !["/api/auth/refresh", "/api/auth/login", "/api/auth/register"].includes(path)) {
    const refreshed = await refreshAccessToken();
    if (refreshed) {
      const retryHeaders = new Headers(options.headers);
      if (options.body && !retryHeaders.has("Content-Type")) retryHeaders.set("Content-Type", "application/json");
      retryHeaders.set("Authorization", `Bearer ${refreshed}`);
      return request<T>(path, { ...options, headers: retryHeaders }, false);
    }
    clearTokens();
    if (typeof window !== "undefined") window.dispatchEvent(new Event("ppa:unauthorized"));
  }
  if (!response.ok) {
    let body: unknown = null;
    try { body = await response.json(); } catch { /* non-JSON error response */ }
    throw new ApiError(extractErrorMessage(body) ?? `Request failed (${response.status}).`, response.status, parseRetryAfter(response.headers.get("Retry-After")), body);
  }
  return decodeResponse<T>(response);
}
export const apiClient = {
  get<T>(path: string, options?: RequestInit): Promise<T> { return request<T>(path, { ...options, method: "GET" }); },
  post<T>(path: string, body?: unknown): Promise<T> { return request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }); },
  patch<T>(path: string, body: unknown): Promise<T> { return request<T>(path, { method: "PATCH", body: JSON.stringify(body) }); },
  put<T>(path: string, body: unknown): Promise<T> { return request<T>(path, { method: "PUT", body: JSON.stringify(body) }); },
  delete<T>(path: string): Promise<T> { return request<T>(path, { method: "DELETE" }); },
};
