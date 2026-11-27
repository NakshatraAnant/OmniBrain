import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../../lib/api";

function stubFetch(status: number, body: unknown) {
  const calls: { url: string; init: RequestInit }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
  });
  return calls;
}

afterEach(() => vi.unstubAllGlobals());

describe("api client", () => {
  it("proxies through /api and sends no CSRF header on GET", async () => {
    const calls = stubFetch(200, { ok: true });
    expect(await api("/v1/tasks")).toEqual({ ok: true });
    expect(calls[0].url).toBe("/api/v1/tasks");
    expect(new Headers(calls[0].init.headers).has("X-CSRF-Token")).toBe(false);
  });
  it("sends the double-submit CSRF token, JSON body and an idempotency key on unsafe methods", async () => {
    vi.stubGlobal("document", { cookie: "other=1; ob_csrf=tok%2B123" });
    const calls = stubFetch(201, { task_id: "t" });
    await api("/v1/tasks", { json: { goal: "x" }, idempotent: true });
    const h = new Headers(calls[0].init.headers);
    expect(calls[0].init.method).toBe("POST");
    expect(h.get("X-CSRF-Token")).toBe("tok+123");
    expect(h.get("Content-Type")).toBe("application/json");
    expect(h.get("Idempotency-Key")).toBeTruthy();
    expect(calls[0].init.body).toBe('{"goal":"x"}');
  });
  it("surfaces the API error envelope as ApiError", async () => {
    stubFetch(409, { error: { code: "conflict", message: "approval already approved", details: { status: "approved" }, request_id: "r1" } });
    const err = await api("/v1/approvals/a/decide", { json: {} }).catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err).toMatchObject({ status: 409, code: "conflict", message: "approval already approved", requestId: "r1" });
  });
});
