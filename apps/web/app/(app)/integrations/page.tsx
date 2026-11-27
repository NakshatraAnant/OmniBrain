"use client";
import { useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { Badge, Button, Card, Empty, ErrorCard, Loadable, Status, useToast } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { ago } from "@/lib/format";

export default function Integrations() {
  const { scope, system } = useScope();
  const d = useApi<any>(`/v1/integrations${qs({ company_id: scope.companyId })}`);
  const [err, setErr] = useState<Error>();
  const [busy, setBusy] = useState<string>();
  const [toast, show] = useToast();
  const act = async (k: string, fn: () => Promise<any>) => { setBusy(k); setErr(undefined); try { const r = await fn(); d.reload(); return r; } catch (e) { setErr(e as Error); } finally { setBusy(undefined); } };
  return (
    <div>
      {toast}
      <PageHeader title="Integrations" sub="Connected → available → health. Live connections use OAuth with minimal scopes; credentials live only in the vault. Mock adapters are explicit and labelled." />
      <ErrorCard error={err} what="Integration action failed" />
      <Loadable state={d} what="Integrations" rows={6}>
        {(x) => {
          const connected = x.connected.filter((c: any) => c.status !== "revoked");
          return (
            <div className="space-y-4">
              <Card title={`Connected (${connected.length})`}>
                {connected.length === 0 ? <Empty title="Nothing connected for this company">Suggested: accounting (read), ads (read + paused drafts), CRM, workspace docs.</Empty> : (
                  <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                    {connected.map((c: any) => (
                      <div key={c.id} className="rounded-lg border border-line p-3 text-sm">
                        <div className="flex items-center justify-between"><p className="font-medium">{c.provider}</p><Badge tone={c.mode === "mock" ? "warn" : "good"}>{c.mode === "mock" ? "MOCK ADAPTER" : "LIVE"}</Badge></div>
                        <p className="text-xs text-mute">{c.company_name || "all companies"} · {c.account_label} · connected {ago(c.created_at)}</p>
                        <p className="mt-1 text-xs">Scopes: {c.scopes?.join(", ") || "—"}</p>
                        <p className="mt-1 text-xs">Health: <Status value={c.health?.status || c.status} /> {c.last_health_at && `checked ${ago(c.last_health_at)}`}</p>
                        {c.status === "expired" && <p className="mt-1 text-xs text-bad">Token expired — re-authenticate.</p>}
                        <div className="mt-2 flex gap-2">
                          <Button busy={busy === `h${c.id}`} onClick={() => act(`h${c.id}`, () => api(`/v1/integrations/${c.id}/health`, { method: "POST" }))}>Check health</Button>
                          {c.mode === "live" && <Button onClick={() => act(`r${c.id}`, async () => { const r = await api<any>(`/v1/integrations/${c.provider}/connect`, { json: { company_id: c.company_id, mode: "live" } }); location.href = r.authorize_url; })}>Re-auth</Button>}
                          <Button variant="danger" busy={busy === `v${c.id}`} onClick={() => act(`v${c.id}`, () => api(`/v1/integrations/${c.id}/revoke`, { method: "POST" })).then(() => show("Revoked; vault credential destroyed", "good"))}>Revoke</Button>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </Card>
              <Card title="Available">
                <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                  {x.available.map((p: any) => (
                    <div key={p.provider} className="rounded-lg border border-line p-3 text-sm">
                      <p className="font-medium">{p.title}</p><p className="text-xs text-mute">{p.category} · {p.auth} · {p.rate_limit_per_min}/min</p>
                      {p.notes && <p className="mt-1 text-xs">{p.notes}</p>}
                      <p className="mt-1 text-xs">Scopes: {p.scopes.join(", ") || "—"}</p>
                      {!p.live_configured && p.auth === "oauth2" && <p className="mt-1 text-xs text-warn">Live connection needs {p.requires.join(" + ")} (OAuth app) in .env</p>}
                      <div className="mt-2 flex flex-wrap gap-2">
                        <Button variant="primary" disabled={!p.live_configured || p.auth === "none"} busy={busy === `l${p.provider}`}
                          onClick={() => act(`l${p.provider}`, async () => { const r = await api<any>(`/v1/integrations/${p.provider}/connect`, { json: { company_id: scope.companyId, mode: "live" } }); if (r?.authorize_url) location.href = r.authorize_url; })}>Connect (live OAuth)</Button>
                        {system?.env !== "production" && <Button busy={busy === `m${p.provider}`} onClick={() => act(`m${p.provider}`, () => api(`/v1/integrations/${p.provider}/connect`, { json: { company_id: scope.companyId, mode: "mock" } })).then((r) => r && show("Mock adapter connected — results will be labelled MOCK", "warn"))}>Connect mock adapter</Button>}
                        {p.docs && <a className="text-xs text-accent" href={p.docs} target="_blank" rel="noreferrer noopener">API docs ↗</a>}
                      </div>
                    </div>
                  ))}
                </div>
              </Card>
            </div>
          );
        }}
      </Loadable>
    </div>
  );
}
