"use client";
// Typed fetch client for the OMNIBRAIN API (proxied at /api). Sends the CSRF header on unsafe methods and surfaces the
// API's consistent error shape {error: {code, message, details, request_id}}.
import { useCallback, useEffect, useRef, useState } from "react";

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public details: unknown = {}, public requestId?: string) {
    super(message);
  }
}

function csrf(): string {
  if (typeof document === "undefined") return "";
  const m = document.cookie.match(/(?:^|; )ob_csrf=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : "";
}

export function uuid(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`;
}

export async function api<T = any>(path: string, opts: RequestInit & { json?: unknown; idempotent?: boolean } = {}): Promise<T> {
  const headers = new Headers(opts.headers);
  const method = (opts.method || (opts.json !== undefined ? "POST" : "GET")).toUpperCase();
  if (opts.json !== undefined) headers.set("Content-Type", "application/json");
  if (method !== "GET" && method !== "HEAD") headers.set("X-CSRF-Token", csrf());
  if (opts.idempotent) headers.set("Idempotency-Key", uuid());
  const res = await fetch(`/api${path}`, { ...opts, method, headers, credentials: "same-origin",
    body: opts.json !== undefined ? JSON.stringify(opts.json) : opts.body });
  const ct = res.headers.get("content-type") || "";
  const body = ct.includes("json") ? await res.json().catch(() => ({})) : await res.text();
  if (!res.ok) {
    const e = (body as any)?.error || {};
    if (res.status === 401 && e.code !== "step_up_required" && typeof window !== "undefined" && !location.pathname.startsWith("/login")
        && !location.pathname.startsWith("/setup")) {
      location.href = `/login?next=${encodeURIComponent(location.pathname + location.search)}`;
    }
    throw new ApiError(res.status, e.code || "http_error", e.message || `HTTP ${res.status}`, e.details, e.request_id);
  }
  return body as T;
}

export interface Loadable<T> {
  data: T | undefined;
  error: ApiError | undefined;
  loading: boolean;
  reload: () => Promise<void>;
  setData: (d: T) => void;
}

/** Minimal SWR-style hook: load on mount / when the path changes, optional polling, manual reload. */
export function useApi<T = any>(path: string | null, pollMs?: number): Loadable<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<ApiError>();
  const [loading, setLoading] = useState<boolean>(!!path);
  const alive = useRef(true);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (alive.current) { setData(d); setError(undefined); }
    } catch (e) {
      if (alive.current) setError(e instanceof ApiError ? e : new ApiError(0, "network", String(e)));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    alive.current = true;
    setLoading(!!path);
    load();
    if (!pollMs) return () => { alive.current = false; };
    const t = setInterval(load, pollMs);
    return () => { alive.current = false; clearInterval(t); };
  }, [load, pollMs, path]);
  return { data, error, loading, reload: load, setData };
}

export function qs(params: Record<string, string | number | boolean | null | undefined>): string {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== null && v !== undefined && v !== "") p.set(k, String(v));
  const s = p.toString();
  return s ? `?${s}` : "";
}
