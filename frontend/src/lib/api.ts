// API client. The access token lives only in memory; the refresh token is an httpOnly cookie
// the browser sends to /api/auth/refresh. No secrets or API keys exist in the frontend.

let accessToken: string | null = null;
let orgId: string | null = null;
let refreshing: Promise<boolean> | null = null;
let onUnauthorized: (() => void) | null = null;

export const setAccessToken = (t: string | null) => { accessToken = t; };
export const getAccessToken = () => accessToken;
export const setOrgId = (id: string | null) => { orgId = id; };
export const getOrgId = () => orgId;
export const setUnauthorizedHandler = (fn: () => void) => { onUnauthorized = fn; };

export class ApiError extends Error {
  status: number;
  detail: unknown;
  fields: Record<string, string>;
  constructor(status: number, detail: unknown, errors?: { field: string; message: string }[]) {
    super(typeof detail === "string" ? detail : (detail as { message?: string })?.message ?? "Request failed");
    this.status = status;
    this.detail = detail;
    this.fields = Object.fromEntries((errors ?? []).map((e) => [e.field, e.message]));
  }
}

export async function refreshSession(): Promise<boolean> {
  if (!refreshing) {
    refreshing = fetch("/api/auth/refresh", { method: "POST", credentials: "same-origin" })
      .then(async (r) => {
        if (!r.ok) return false;
        setAccessToken((await r.json()).access_token);
        return true;
      })
      .catch(() => false)
      .finally(() => setTimeout(() => (refreshing = null), 0));
  }
  return refreshing;
}

type Opts = { method?: string; body?: unknown; form?: FormData; headers?: Record<string, string>; org?: boolean; raw?: boolean };

export async function api<T = any>(path: string, opts: Opts = {}, retried = false): Promise<T> {
  const headers: Record<string, string> = { ...(opts.headers ?? {}) };
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  if (opts.org !== false && orgId) headers["X-Org-Id"] = orgId;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(`/api${path}`, { method: opts.method ?? (body ? "POST" : "GET"), headers, body, credentials: "same-origin" });
  if (res.status === 401 && !retried && !path.startsWith("/auth/login") && !path.startsWith("/auth/refresh") && !path.startsWith("/auth/mfa/verify")) {
    if (await refreshSession()) return api<T>(path, opts, true);
    onUnauthorized?.();
  }
  if (!res.ok) {
    let data: any = null;
    try { data = await res.json(); } catch { /* non-JSON error */ }
    throw new ApiError(res.status, data?.detail ?? `Request failed (${res.status})`, data?.errors);
  }
  if (opts.raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  return res.json();
}

export function errorText(e: unknown): string {
  if (e instanceof ApiError) {
    const d = e.detail as any;
    if (d && typeof d === "object" && d.failed_rules) return `${d.message} ${d.failed_rules.join(" · ")}`;
    return e.message;
  }
  return "Something went wrong. Check your connection and try again.";
}

export async function downloadFile(path: string, fallbackName: string) {
  const res = await api<Response>(path, { raw: true });
  const blob = await res.blob();
  const cd = res.headers.get("content-disposition") ?? "";
  const name = /filename="([^"]+)"/.exec(cd)?.[1] ?? fallbackName;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
