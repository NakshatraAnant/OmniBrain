"use client";
import Link from "next/link";
import { useState } from "react";
import { Bars, Gauge, LineChart } from "@/components/charts";
import { PageHeader } from "@/components/shell";
import { Badge, Button, Card, ErrorCard, inputCls, Loadable, Status, Table, Td, useToast } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { usd } from "@/lib/format";

export default function Costs() {
  const c = useApi<any>("/v1/costs", 15000);
  const [b, setB] = useState({ company_id: "", cap: "" });
  const [err, setErr] = useState<Error>();
  const [toast, show] = useToast();
  return (
    <div>
      {toast}
      <PageHeader title="Cost Dashboard" sub="Month-to-date vs budget → by company / specialist / model → top tasks. Hard caps halt execution (task fails with budget_exhausted)." />
      <ErrorCard error={err} />
      <Loadable state={c} what="Costs" rows={8}>
        {(x) => (
          <div className="space-y-4">
            <div className="grid gap-4 lg:grid-cols-3">
              <Card title="Month to date" actions={<Status value={x.state} />}>
                <p className="text-2xl font-semibold tabular-nums">{usd(x.total_usd, 4)}</p>
                <div className="mt-2"><Gauge value={x.total_usd} max={x.tenant_budget?.monthly_cap_usd} label="Tenant monthly cap" /></div>
                <p className="mt-2 text-xs text-mute">Model mode {x.model_mode}{x.model_mode !== "live" ? " — mock calls are metered at $0; search/tool costs are real list prices recorded as simulated when mock." : ""}</p>
                {!x.metering_gap.ok && <p className="mt-2 text-xs text-bad" role="alert">Metering gap: {x.metering_gap.model_calls} model calls vs {x.metering_gap.metered_model_events} cost events.</p>}
              </Card>
              <Card title="By kind"><Bars unit="$" label="Spend by kind" data={x.by_kind.map((k: any) => ({ label: k.kind, value: Number(k.usd) }))} /></Card>
              <Card title="Daily"><LineChart label="Daily spend" points={x.daily.map((d: any) => ({ x: d.day, y: Number(d.usd) }))} height={120} /></Card>
            </div>
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="By company">
                <Table head={["Company", "Spend", "Cap", ""]}>{x.by_company.map((r: any) => (
                  <tr key={r.id}><Td>{r.name}</Td><Td className="tabular-nums">{usd(r.usd)}{Number(r.simulated_usd) > 0 && <Badge tone="warn">simulated {usd(r.simulated_usd)}</Badge>}</Td><Td>{r.cap_usd ? usd(r.cap_usd, 2) : "—"}</Td>
                    <Td className="w-40">{r.cap_usd && <Gauge value={Number(r.usd)} max={Number(r.cap_usd)} label="" />}</Td></tr>))}</Table>
              </Card>
              <Card title="By specialist & model">
                <Bars unit="$" label="Spend by specialist" data={x.by_specialist.map((r: any) => ({ label: r.specialist, value: Number(r.usd) }))} />
                <div className="mt-3"><Bars unit="$" label="Spend by model" data={x.by_model.map((r: any) => ({ label: r.model || "—", value: Number(r.usd) }))} /></div>
              </Card>
            </div>
            <Card title="Top tasks">
              <Table head={["Task", "Company", "Cost"]}>{x.top_tasks.map((t: any) => <tr key={t.id}><Td><Link className="hover:underline" href={`/tasks/${t.id}`}>{t.goal.slice(0, 90)}</Link></Td><Td className="text-xs">{t.company_name}</Td><Td className="tabular-nums">{usd(t.usd)}</Td></tr>)}</Table>
            </Card>
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Set budgets & hard caps">
                <form className="grid gap-2 sm:grid-cols-[1fr_8rem_auto]" onSubmit={async (e) => { e.preventDefault(); setErr(undefined); try { await api("/v1/budgets", { method: "PUT", json: { company_id: b.company_id || null, monthly_cap_usd: Number(b.cap), hard_cap: true } }); show("Budget saved", "good"); c.reload(); } catch (er) { setErr(er as Error); } }}>
                  <select aria-label="Budget scope" className={inputCls} value={b.company_id} onChange={(e) => setB({ ...b, company_id: e.target.value })}><option value="">Whole tenant</option>{x.by_company.map((r: any) => <option key={r.id} value={r.id}>{r.name}</option>)}</select>
                  <input aria-label="Monthly cap USD" required type="number" min={0} step={1} className={inputCls} placeholder="cap $" value={b.cap} onChange={(e) => setB({ ...b, cap: e.target.value })} />
                  <Button type="submit" variant="primary">Save cap</Button>
                </form>
                <p className="mt-2 text-xs text-mute">Alerts fire at 50 / 80 / 100%; at 100% the cap blocks further model and tool calls.</p>
              </Card>
              <Card title="Alerts this month">{x.alerts.length === 0 ? <p className="text-sm text-mute">No budget alerts.</p> : <ul className="space-y-1 text-sm">{x.alerts.map((a: any) => <li key={a.id}><Badge tone={a.threshold >= 100 ? "bad" : "warn"}>{a.threshold}%</Badge> {a.company_name || "tenant"}</li>)}</ul>}</Card>
            </div>
          </div>
        )}
      </Loadable>
    </div>
  );
}
