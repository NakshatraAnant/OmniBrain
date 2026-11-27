"use client";
import Link from "next/link";
import { Gauge, Sparkline } from "@/components/charts";
import { PageHeader } from "@/components/shell";
import { ActionClass, Badge, Card, Empty, ErrorCard, Skeleton, Stat, Status } from "@/components/ui";
import { useApi } from "@/lib/api";
import { ago, num, usd } from "@/lib/format";

export default function Dashboard() {
  const d = useApi<any>("/v1/dashboard", 15000);
  if (d.error && !d.data) return <ErrorCard error={d.error} retry={d.reload} what="Dashboard unavailable" />;
  const x = d.data;
  const loading = !x;
  return (
    <div className="space-y-4">
      <PageHeader title="Main Dashboard" sub="Cross-company overview: alerts → approvals → KPI exceptions → running work → spend" />
      {loading ? <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[0, 1, 2, 3].map((i) => <div key={i} className="skeleton h-20" />)}</div> : (
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
          <Stat label="Alerts" value={x.alerts.length} tone={x.alerts.length ? "warn" : "good"} sub={x.health.kill_switch ? "kill switch active" : "no kill switch"} />
          <Stat label="Approvals pending" value={x.pending_approvals.length} tone={x.pending_approvals.length ? "warn" : "neutral"} sub={<Link className="text-accent" href="/approvals">Open Approval Centre</Link>} />
          <Stat label="KPI exceptions" value={x.kpi_exceptions.length} tone={x.kpi_exceptions.length ? "bad" : "good"} sub="vs target ± warn threshold" />
          <Stat label="Spend this month" value={usd(x.spend.month_usd, 2)} sub={x.spend.cap_usd ? `of ${usd(x.spend.cap_usd, 2)} cap` : "no cap"} />
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="Alerts" className="lg:col-span-1">
          {loading ? <Skeleton /> : x.alerts.length === 0 ? <p className="text-sm text-mute">No open alerts.</p> : (
            <ul className="space-y-2">{x.alerts.map((a: any) => <li key={a.id} className="text-sm"><Status value={a.severity} /> <Link href={a.link || "#"} className="font-medium hover:underline">{a.title}</Link><p className="text-xs text-mute">{a.body} · {ago(a.created_at)}</p></li>)}</ul>
          )}
        </Card>
        <Card title="Approvals pending" className="lg:col-span-2">
          {loading ? <Skeleton /> : x.pending_approvals.length === 0 ? <p className="text-sm text-mute">Nothing needs you right now.</p> : (
            <ul className="divide-y divide-line">{x.pending_approvals.map((a: any) => (
              <li key={a.id} className="flex flex-wrap items-center gap-2 py-1.5 text-sm"><ActionClass value={a.action_class} /><span className="flex-1">{a.summary}</span>
                <span className="text-xs text-mute">{a.company_name} · expires {ago(a.expires_at)}</span><Link className="text-accent" href={`/approvals?id=${a.id}`}>Review</Link></li>))}</ul>
          )}
        </Card>
      </div>
      <Card title="Companies" actions={<span className="text-xs text-mute">drill into a company</span>}>
        {loading ? <Skeleton rows={2} /> : (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {x.companies.map((c: any) => {
              const kpis = x.kpis.filter((k: any) => k.company_id === c.id);
              return (
                <Link key={c.id} href={`/companies/${c.id}`} className="rounded-lg border border-line p-3 hover:border-accent">
                  <div className="flex items-center justify-between gap-2"><p className="font-medium">{c.name}</p>{c.is_sample && <Badge tone="warn">SAMPLE DATA</Badge>}</div>
                  <p className="text-xs text-mute">{c.active_tasks} active tasks · {c.pending_approvals} approvals · {usd(c.spend_usd, 4)} this month</p>
                  {kpis.length === 0 ? <p className="mt-2 text-xs text-mute">Connect a data source to see KPIs.</p> : (
                    <ul className="mt-2 space-y-1">{kpis.map((k: any) => {
                      const s = (k.series || []).map((p: any) => Number(p.v));
                      const exc = x.kpi_exceptions.find((e: any) => e.kpi_id === k.id);
                      return <li key={k.id} className="flex items-center justify-between gap-2 text-xs"><span className="truncate">{k.name}</span>
                        <span className="flex items-center gap-2"><Sparkline values={s} width={80} height={20} label={k.name} /><span className={exc ? "text-bad" : ""}>{num(s.at(-1))}{k.unit === "%" ? "%" : ""}</span></span></li>;
                    })}</ul>
                  )}
                </Link>
              );
            })}
            {x.companies.length === 0 && <Empty title="No companies yet">Create one in Settings or via the API.</Empty>}
          </div>
        )}
      </Card>
      <div className="grid gap-4 lg:grid-cols-3">
        <Card title="KPI exceptions">
          {loading ? <Skeleton /> : x.kpi_exceptions.length === 0 ? <p className="text-sm text-mute">All KPIs within threshold.</p> : (
            <ul className="space-y-1 text-sm">{x.kpi_exceptions.map((e: any) => <li key={e.kpi_id}><span className="font-medium">{e.name}</span> <span className="text-bad">{e.gap_pct}%</span> vs target {num(e.target)} {e.is_sample && <Badge tone="warn">sample</Badge>}</li>)}</ul>
          )}
        </Card>
        <Card title="Running work">
          {loading ? <Skeleton /> : x.running.length === 0 ? <p className="text-sm text-mute">Nothing running.</p> : (
            <ul className="space-y-1 text-sm">{x.running.map((t: any) => <li key={t.id}><Status value={t.status} /> <Link className="hover:underline" href={`/tasks/${t.id}`}>{t.goal.slice(0, 70)}</Link></li>)}</ul>
          )}
        </Card>
        <Card title="Cost & operational health">
          {loading ? <Skeleton /> : (
            <div className="space-y-3 text-sm">
              <Gauge value={x.spend.month_usd} max={x.spend.cap_usd} label="Month-to-date vs tenant cap" />
              <p>Model mode: <Badge tone={x.health.model_mode === "live" ? "good" : "warn"}>{x.health.model_mode}</Badge></p>
              <p>Failed tasks (24 h): {x.health.failed_tasks_24h} · parked workflows: {x.health.parked_workflows_24h}</p>
              <p className="text-xs text-mute">Recent: {x.recent_activity.slice(0, 3).map((a: any) => a.action).join(", ")}</p>
            </div>
          )}
        </Card>
      </div>
    </div>
  );
}
