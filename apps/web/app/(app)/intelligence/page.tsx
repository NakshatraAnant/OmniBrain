"use client";
import Link from "next/link";
import { useState } from "react";
import { Gauge } from "@/components/charts";
import { PageHeader } from "@/components/shell";
import { ActionClass, Badge, Button, Card, Empty, ErrorCard, inputCls, Loadable, Status } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { usd } from "@/lib/format";

export default function MasterIntelligence() {
  const d = useApi<any>("/v1/intelligence", 10000);
  const [sel, setSel] = useState<string | null>(null);
  const [budget, setBudget] = useState("");
  const [err, setErr] = useState<Error>();
  return (
    <div>
      <PageHeader title="Master Intelligence" sub="Orchestrator plans → routing decisions → budgets. One runtime, fourteen specialist configurations." />
      <ErrorCard error={err} />
      <Loadable state={d} what="Plans" rows={8} empty={(x) => (x.plans.length === 0 ? <Empty title="No plans yet">Give an instruction in the Command Center.</Empty> : null)}>
        {(x) => {
          const p = x.plans.find((y: any) => y.id === sel) || x.plans[0];
          return (
            <div className="grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)]">
              <Card title="Current & recent plans">
                <ul className="-mx-2 max-h-[70vh] overflow-y-auto">{x.plans.map((y: any) => (
                  <li key={y.id}><button onClick={() => setSel(y.id)} className={`w-full rounded px-2 py-1.5 text-left text-sm hover:bg-bg ${p?.id === y.id ? "bg-accent/10" : ""}`}>
                    <span className="line-clamp-2">{y.goal}</span><span className="text-[11px] text-mute"><Status value={y.status} /> {y.intent} · {y.company_name}</span></button></li>))}</ul>
              </Card>
              {p && (
                <div className="space-y-4">
                  <Card title="Plan tree" actions={<Link className="text-sm text-accent" href={`/tasks/${p.id}`}>Open task</Link>}>
                    <p className="mb-2 text-sm">{p.plan.summary} <Badge>{p.plan.planner || "model"}</Badge> <Badge tone={p.plan.model_mode === "live" ? "good" : "warn"}>{p.plan.model_mode}</Badge></p>
                    <ul className="space-y-1 border-l border-line pl-3">{p.plan.steps.map((s: any) => (
                      <li key={s.id} className="text-sm"><span className="font-mono text-xs text-mute">{s.id}{s.depends_on?.length ? ` ← ${s.depends_on.join(",")}` : ""}</span> <ActionClass value={s.action_class} /> <Badge>{s.specialist}</Badge> <span className="font-mono text-xs">{s.tool || s.kind}</span> — {s.purpose}</li>))}</ul>
                    {p.plan.fallback_reason && <p className="mt-2 text-xs text-warn">Planner fell back to the deterministic plan: {JSON.stringify(p.plan.fallback_reason)}</p>}
                  </Card>
                  <Card title="Routing explanation">
                    {p.routing ? (<>
                      <p className="text-sm">Owner <b>{p.routing.owner}</b>{p.routing.contributors?.length ? `; contributors ${p.routing.contributors.join(", ")}` : ""}.</p>
                      <ul className="mt-1 list-disc pl-5 text-xs text-mute">{p.routing.rationale?.map((r: string) => <li key={r}>{r}</li>)}</ul>
                      <p className="mt-2 text-xs">Scores: {Object.entries(p.routing.scores || {}).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>
                    </>) : <p className="text-sm text-mute">Routing details not recorded for this task.</p>}
                  </Card>
                  <Card title="Budget">
                    <Gauge value={Number(p.spent_usd)} max={Number(p.budget_usd)} label={`Task spend ${usd(p.spent_usd)} of ${usd(p.budget_usd, 2)}`} />
                    {!["done", "failed", "cancelled"].includes(p.status) && (
                      <form className="mt-2 flex gap-2" onSubmit={async (e) => { e.preventDefault(); setErr(undefined); try { await api(`/v1/tasks/${p.id}/budget`, { method: "PATCH", json: { budget_usd: Number(budget) } }); d.reload(); } catch (er) { setErr(er as Error); } }}>
                        <input aria-label="New budget" type="number" min={0} step={0.5} className={`${inputCls} w-32`} value={budget} onChange={(e) => setBudget(e.target.value)} placeholder="new $" />
                        <Button type="submit">Change budget</Button>
                      </form>
                    )}
                  </Card>
                </div>
              )}
              <Card title="Model routing table" className="lg:col-span-2">
                <p className="mb-2 text-sm">Mode <Badge tone={x.models.mode === "live" ? "good" : "warn"}>{x.models.mode}</Badge> · routes v{x.models.routes_version} · providers: {x.models.providers_configured.join(", ") || "none configured (mock)"}</p>
                <ul className="grid gap-1 text-xs sm:grid-cols-2">{Object.entries(x.models.routes).map(([k, r]: any) => <li key={k}><span className="font-mono">{k}</span>: {r.primary}{r.fallback ? ` → ${r.fallback}` : ""}</li>)}</ul>
              </Card>
            </div>
          );
        }}
      </Loadable>
    </div>
  );
}
