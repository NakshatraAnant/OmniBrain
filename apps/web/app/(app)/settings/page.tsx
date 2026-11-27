"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { enablePush } from "@/components/sw-register";
import { ActionClass, Badge, Button, Card, Confirm, ErrorCard, Field, inputCls, Loadable, Status, Tabs, useToast } from "@/components/ui";
import { api, ApiError, useApi } from "@/lib/api";
import { dt } from "@/lib/format";
import { registerPasskey, stepUp } from "@/lib/webauthn";

function Settings() {
  const { scope, companies, me, system } = useScope();
  const [tab, setTab] = useState(useSearchParams().get("tab") || "models");
  const s = useApi<any>("/v1/settings");
  const pol = useApi<any>("/v1/policies");
  const ks = useApi<any[]>("/v1/killswitch");
  const devices = useApi<any[]>("/v1/bridge/devices", 5000);
  const dels = useApi<any[]>("/v1/deletion-requests");
  const [toast, show] = useToast();
  const [err, setErr] = useState<Error>();
  const [kill, setKill] = useState<{ scope: string } | null>(null);
  const [reason, setReason] = useState("");
  const [sim, setSim] = useState({ tool: "ads.update_budget", args: '{"platform":"meta","campaign_id":"x","new_daily_budget_inr":8000,"delta_pct":15,"projected_inr":50000}', specialist: "growth", untrusted: false });
  const [simOut, setSimOut] = useState<any>(null);
  const [policyText, setPolicyText] = useState<string>("");
  const [token, setToken] = useState<any>(null);
  const [retention, setRetention] = useState<any>(null);
  const [delReq, setDelReq] = useState({ kind: "company", target: "" });
  const act = async (fn: () => Promise<unknown>, m: string) => { setErr(undefined); try { await fn(); show(m, "good"); } catch (e) { setErr(e as Error); } };
  const withStepUp = async (fn: () => Promise<unknown>) => {
    try { await fn(); } catch (e) { if (e instanceof ApiError && e.code === "step_up_required") { await stepUp(); await fn(); } else throw e; }
  };
  const activeKs = (ks.data || []).filter((k) => k.active);
  return (
    <div>
      {toast}
      <PageHeader title="Settings" sub="Models → budgets → security → retention → policies → bridge → kill switch" />
      <ErrorCard error={err} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "models", label: "Models" }, { id: "security", label: "Security" }, { id: "retention", label: "Retention & data" },
        { id: "policies", label: "Autonomy policies" }, { id: "bridge", label: "Bridge devices" }, { id: "kill", label: activeKs.length ? "Kill switch ●" : "Kill switch" }]} />
      <div className="mt-3">
        {tab === "models" && <Loadable state={s} what="Settings">{(x) => (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Model routing">
              <p className="text-sm">Mode <Badge tone={x.models.mode === "live" ? "good" : "warn"}>{x.models.mode}</Badge> · providers {x.models.providers_configured.join(", ") || "none"}</p>
              {x.models.mode !== "live" && <p className="mt-2 text-xs text-warn">No provider key is configured. Set OMNIBRAIN_ANTHROPIC_API_KEY and/or OMNIBRAIN_OPENAI_API_KEY in .env and restart; all model output is currently produced by the labelled deterministic MOCK.</p>}
              <ul className="mt-2 space-y-0.5 text-xs">{Object.entries(x.models.routes).map(([k, r]: any) => <li key={k}><span className="font-mono">{k}</span>: {r.primary}{r.fallback ? ` → ${r.fallback}` : ""}</li>)}</ul>
            </Card>
            <Card title="Embeddings & retrieval"><p className="text-sm">Provider {x.embedding.provider} · {x.embedding.model} · reranker {x.embedding.reranker}</p><p className="mt-1 text-xs text-mute">Active embedder: {system?.embedding}</p></Card>
            <Card title="Budgets"><p className="text-sm">Budgets and hard caps are managed on the <a className="text-accent" href="/costs">Cost Dashboard</a>.</p></Card>
            <Card title="Notifications (Web Push)">
              <p className="text-sm">VAPID {system?.push?.vapid_configured ? <Badge tone="good">configured</Badge> : <Badge tone="warn">not configured</Badge>}</p>
              <div className="mt-2 flex gap-2">
                <Button onClick={() => act(async () => { const v = await api<any>("/v1/push/vapid"); if (!v.public_key) throw new Error("VAPID keys not configured"); const sub = await enablePush(v.public_key); await api("/v1/push/subscribe", { json: sub.toJSON() }); }, "This device will receive approval notifications")}>Enable on this device</Button>
                <Button variant="ghost" onClick={() => act(() => api("/v1/push/test", { method: "POST" }), "Test notification sent")}>Send test</Button>
              </div>
            </Card>
          </div>)}</Loadable>}
        {tab === "security" && <Loadable state={s} what="Settings">{(x) => (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Your sign-in">
              <p className="text-sm">{me?.email} · role {me?.role} · method {me?.auth_method} · passkeys {me?.passkeys}</p>
              <p className="text-xs text-mute">Session expires {dt(me?.session_expires_at)} (idle {x.security.session_idle_minutes} min) · step-up {me?.step_up_valid ? "valid" : "required for C5–C8 / kill switch"}</p>
              <div className="mt-2 flex gap-2"><Button onClick={() => act(() => registerPasskey(undefined, "Additional passkey"), "Passkey added")}>Add passkey</Button><Button variant="ghost" onClick={() => act(() => stepUp(), "Re-authenticated")}>Re-authenticate now</Button></div>
            </Card>
            <Card title="Security controls">
              <ul className="space-y-1 text-sm">
                <li>Dev login: {x.security.dev_login_enabled ? <Badge tone="bad">enabled (development only)</Badge> : <Badge tone="good">disabled</Badge>}</li>
                <li>Highest enabled action class: <ActionClass value={x.security.max_enabled_action_class} /> (C3+ still require approval; C5 denied in v1)</li>
                <li>Egress allow-list: <span className="text-xs">{x.security.egress_allowlist.join(", ")}</span></li>
                <li>Sandbox: {system?.sandbox?.status === "ok" ? <Badge tone="good">reachable · network blocked</Badge> : <Badge tone="bad">unreachable</Badge>}</li>
              </ul>
            </Card>
          </div>)}</Loadable>}
        {tab === "retention" && <Loadable state={s} what="Settings">{(x) => {
          const r = retention || x.retention;
          return (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Retention">
                <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); act(() => api("/v1/settings/retention", { method: "PUT", json: r }), "Retention saved"); }}>
                  <Field label="Traces (months)">{(id) => <input id={id} type="number" min={1} className={inputCls} value={r.traces_months} onChange={(e) => setRetention({ ...r, traces_months: Number(e.target.value) })} />}</Field>
                  <Field label="Raw web fetches (days)">{(id) => <input id={id} type="number" min={1} className={inputCls} value={r.web_fetch_days} onChange={(e) => setRetention({ ...r, web_fetch_days: Number(e.target.value) })} />}</Field>
                  <Button type="submit">Save</Button>
                </form>
              </Card>
              <Card title="Export & deletion">
                <Button onClick={() => act(async () => { const res = await fetch("/api/v1/export", { method: "POST", headers: { "X-CSRF-Token": decodeURIComponent(document.cookie.match(/ob_csrf=([^;]+)/)?.[1] || ""), "Content-Type": "application/json" }, body: "{}" });
                  if (!res.ok) throw new Error(`export failed (${res.status})`); const blob = await res.blob(); const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "omnibrain-export.zip"; a.click(); }, "Export downloaded")}>Export all data (zip)</Button>
                <form className="mt-3 grid gap-2 sm:grid-cols-[8rem_1fr_auto]" onSubmit={(e) => { e.preventDefault(); act(() => api("/v1/delete-request", { json: { kind: delReq.kind, target_id: delReq.target, confirm: `delete ${delReq.kind} ${delReq.target}` } }).then(() => dels.reload()), "Deletion request recorded"); }}>
                  <select aria-label="Deletion kind" className={inputCls} value={delReq.kind} onChange={(e) => setDelReq({ ...delReq, kind: e.target.value })}><option>company</option><option>project</option><option>document</option><option>memory</option></select>
                  <input aria-label="Target id" required className={inputCls} placeholder="target id" value={delReq.target} onChange={(e) => setDelReq({ ...delReq, target: e.target.value })} />
                  <Button type="submit" variant="danger">Request deletion</Button>
                </form>
                <ul className="mt-2 space-y-0.5 text-xs">{(dels.data || []).slice(0, 8).map((d) => <li key={d.id}><Status value={d.status} /> {d.kind} {d.target_id?.slice(0, 8)} · requested {dt(d.requested_at)} · due {dt(d.due_by)}</li>)}</ul>
              </Card>
            </div>
          );
        }}</Loadable>}
        {tab === "policies" && <Loadable state={pol} what="Policies">{(x) => (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title={`Active policy v${x.version}`}>
              <textarea aria-label="Policy JSON" rows={18} className={`${inputCls} font-mono text-[11px]`} value={policyText || JSON.stringify(x.active, null, 1)} onChange={(e) => setPolicyText(e.target.value)} />
              <Button className="mt-2" onClick={() => act(async () => { await api("/v1/policies", { method: "PUT", json: { policy: JSON.parse(policyText || JSON.stringify(x.active)), note: "edited in Settings" } }); setPolicyText(""); pol.reload(); }, "New policy version saved (audited)")}>Save as new version</Button>
              <ul className="mt-3 space-y-0.5 text-xs text-mute">{x.history.slice(0, 6).map((h: any) => <li key={h.id}>v{h.version} {h.active && <Badge tone="good">active</Badge>} · {h.note} · {dt(h.created_at)} · {h.source_hash.slice(0, 10)}</li>)}</ul>
            </Card>
            <div className="space-y-4">
              <Card title="Simulate a tool call (“what would happen if…”)">
                <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); act(async () => setSimOut(await api("/v1/policies/simulate", { json: { tool: sim.tool, args: JSON.parse(sim.args), context: { specialist: sim.specialist, company_id: scope.companyId, influenced_by_untrusted_content: sim.untrusted } } })), "Simulated"); }}>
                  <input aria-label="Tool" className={inputCls} value={sim.tool} onChange={(e) => setSim({ ...sim, tool: e.target.value })} />
                  <input aria-label="Specialist" className={inputCls} value={sim.specialist} onChange={(e) => setSim({ ...sim, specialist: e.target.value })} />
                  <textarea aria-label="Arguments JSON" rows={3} className={`${inputCls} font-mono text-xs`} value={sim.args} onChange={(e) => setSim({ ...sim, args: e.target.value })} />
                  <label className="flex items-center gap-1 text-sm"><input type="checkbox" checked={sim.untrusted} onChange={(e) => setSim({ ...sim, untrusted: e.target.checked })} /> influenced by untrusted content</label>
                  <Button type="submit" variant="primary">Simulate</Button>
                </form>
                {simOut && <div className="mt-2 text-sm"><Status value={simOut.decision} /> <ActionClass value={simOut.action_class} /><ul className="mt-1 list-disc pl-5 text-xs">{simOut.reasons.map((r: string) => <li key={r}>{r}</li>)}</ul></div>}
              </Card>
              <Card title="Permission matrix (Table 204)">
                <div className="overflow-x-auto"><table className="text-[11px]"><thead><tr><th className="pr-2 text-left">Specialist</th>{["C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"].map((c) => <th key={c} className="px-1">{c}</th>)}</tr></thead>
                  <tbody>{Object.entries(x.matrix).map(([sid, row]: any) => <tr key={sid}><td className="pr-2">{sid}</td>{["C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"].map((c) => <td key={c} className={`px-1 text-center ${row[c] === "Y" ? "text-good" : row[c] === "A" ? "text-warn" : row[c] === "D" ? "text-accent" : "text-mute"}`}>{row[c]}</td>)}</tr>)}</tbody></table></div>
                <p className="mt-1 text-[11px] text-mute">Y autonomous within limits · A approval · D draft only · N forbidden</p>
              </Card>
            </div>
          </div>)}</Loadable>}
        {tab === "bridge" && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Enrol a device (outbound-only mTLS bridge)">
              <p className="text-sm text-mute">The daemon on your machine connects out to the gateway with a device certificate. It executes only signed tasks inside allow-listed folders and commands, without a shell, and prompts locally.</p>
              <Button className="mt-2" variant="primary" onClick={() => act(async () => setToken(await api("/v1/bridge/enroll-token", { method: "POST" })), "Enrolment token created (30 min)")}>Create enrolment token</Button>
              {token && <pre className="mt-2 overflow-x-auto whitespace-pre-wrap rounded bg-bg p-2 text-[11px]">{token.command}</pre>}
            </Card>
            <Card title="Devices">
              <Loadable state={devices} what="Devices" empty={(d) => (d.length === 0 ? <p className="text-sm text-mute">No devices enrolled.</p> : null)}>
                {(d) => <ul className="space-y-2 text-sm">{d.map((x) => (
                  <li key={x.id} className="rounded-xl border border-line bg-panel-2 p-3"><p className="flex flex-wrap items-center gap-2 font-medium">{x.name} <Status value={x.status} /> <span className="font-mono text-[11px] text-mute">{x.cert_fingerprint?.slice(0, 16)}</span></p>
                    <p className="text-xs text-mute">Folders: {x.capabilities.folders.join(", ") || "—"} · Commands: {x.capabilities.commands.join(", ") || "—"} · local prompt {String(x.capabilities.require_local_prompt)}</p>
                    <p className="text-xs text-mute">Last seen {dt(x.last_seen_at)} · {x.tasks} tasks</p>
                    <div className="mt-1 flex gap-2">
                      {x.status === "pending" && <Button variant="primary" onClick={() => act(() => api(`/v1/bridge/devices/${x.id}/approve`, { method: "POST" }).then(devices.reload), "Device approved; certificate issued")}>Approve</Button>}
                      {x.status !== "revoked" && <Button variant="danger" onClick={() => act(() => api(`/v1/bridge/devices/${x.id}/revoke`, { method: "POST" }).then(devices.reload), "Device revoked — its certificate is refused")}>Revoke</Button>}
                    </div></li>))}</ul>}
              </Loadable>
            </Card>
          </div>
        )}
        {tab === "kill" && (
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title="Kill switch (guarded)">
              <p className="text-sm text-mute">Pauses all autonomous execution: running workflows stop at their next activity boundary, schedules stop firing, and non-read tool calls are denied. Requires recent passkey re-authentication.</p>
              <label htmlFor="ks-reason" className="mt-3 block text-xs text-mute">Reason (recorded in the audit log)</label>
              <input id="ks-reason" className={inputCls} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="e.g. suspicious campaign activity" />
              <div className="mt-2 flex flex-wrap gap-2">
                <Button variant="danger" disabled={reason.length < 3} onClick={() => setKill({ scope: "global" })}>Pause everything</Button>
                {scope.companyId && <Button variant="danger" disabled={reason.length < 3} onClick={() => setKill({ scope: scope.companyId! })}>Pause {companies.find((c) => c.id === scope.companyId)?.name}</Button>}
              </div>
            </Card>
            <Card title="Active / recent">
              <ul className="space-y-1 text-sm">{(ks.data || []).map((k) => <li key={k.id}>{k.active ? <Badge tone="bad">ACTIVE</Badge> : <Badge>released</Badge>} {k.company_name || "global"} — {k.reason} · {dt(k.activated_at)}
                {k.active && <Button variant="ghost" onClick={() => act(() => withStepUp(() => api(`/v1/killswitch?scope=${k.company_id || "global"}`, { method: "DELETE" })).then(() => ks.reload()), "Released — paused workflows resume")}>Release</Button>}</li>)}</ul>
            </Card>
          </div>
        )}
      </div>
      <Confirm open={!!kill} danger title="Activate kill switch?" confirmText="Pause execution" typed="PAUSE" onCancel={() => setKill(null)}
        body={<>This immediately pauses {kill?.scope === "global" ? "all companies" : "this company"}. Type PAUSE to confirm.</>}
        onConfirm={() => { const k = kill!; setKill(null); act(() => withStepUp(() => api("/v1/killswitch", { json: { scope: k.scope, reason } })).then(() => ks.reload()), "Kill switch active"); }} />
    </div>
  );
}
export default function Page() { return <Suspense><Settings /></Suspense>; }
