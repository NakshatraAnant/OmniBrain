"use client";
import Link from "next/link";
import { use, useState } from "react";
import { Sparkline } from "@/components/charts";
import { PageHeader } from "@/components/shell";
import { Badge, Button, Card, Empty, ErrorCard, Field, inputCls, Loadable, Stat, Status, Tabs } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { num } from "@/lib/format";

export default function CompanyWorkspace({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const c = useApi<any>(`/v1/companies/${id}`);
  const [tab, setTab] = useState("profile");
  const [err, setErr] = useState<Error>();
  const [edit, setEdit] = useState<any>(null);
  const [goal, setGoal] = useState({ title: "", metric: "", target: "" });
  const [proj, setProj] = useState({ name: "", goal: "" });
  const run = async (fn: () => Promise<unknown>) => { setErr(undefined); try { await fn(); await c.reload(); } catch (e) { setErr(e as Error); } };
  return (
    <Loadable state={c} what="Company" rows={6}>
      {(x) => {
        const setup = [["Profile described", !!x.profile?.description], ["At least one goal", x.goals.length > 0], ["KPIs defined", x.kpis.length > 0],
          ["A project created", x.projects.length > 0], ["A data source connected", x.integrations.length > 0], ["Company documents uploaded", (x.documents?.n || 0) > 0]] as const;
        return (
          <div className="space-y-4">
            <PageHeader title={x.name} sub={<>{x.industry_pack || "no industry pack"} · {x.currency} · FY starts month {x.fiscal_year_start} {x.is_sample && <Badge tone="warn">SAMPLE DATA</Badge>}</>}
              actions={<Link href="/" className="rounded-md border border-line px-3 py-1.5 text-sm">Open in Command Center</Link>} />
            <Tabs value={tab} onChange={setTab} tabs={[{ id: "profile", label: "Profile" }, { id: "goals", label: `Goals (${x.goals.length})` }, { id: "kpis", label: `KPIs (${x.kpis.length})` },
              { id: "projects", label: `Projects (${x.projects.length})` }, { id: "memory", label: "Memory" }, { id: "integrations", label: `Integrations (${x.integrations.length})` }]} />
            <ErrorCard error={err} />
            {tab === "profile" && (
              <div className="grid gap-4 lg:grid-cols-2">
                <Card title="Profile" actions={<Button onClick={() => setEdit(edit ? null : { description: x.profile?.description || "", industry_pack: x.industry_pack || "" })}>{edit ? "Cancel" : "Edit profile"}</Button>}>
                  {edit ? (
                    <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); run(() => api(`/v1/companies/${id}`, { method: "PATCH", json: { industry_pack: edit.industry_pack, profile: { description: edit.description } } })).then(() => setEdit(null)); }}>
                      <Field label="Description">{(fid) => <textarea id={fid} className={inputCls} value={edit.description} onChange={(e) => setEdit({ ...edit, description: e.target.value })} />}</Field>
                      <Field label="Industry pack">{(fid) => <input id={fid} className={inputCls} value={edit.industry_pack} onChange={(e) => setEdit({ ...edit, industry_pack: e.target.value })} />}</Field>
                      <Button type="submit" variant="primary">Save</Button>
                    </form>
                  ) : <p className="text-sm">{x.profile?.description || <span className="text-mute">No description yet.</span>}</p>}
                  <dl className="mt-3 grid grid-cols-2 gap-1 text-xs text-mute"><dt>Monthly ads cap</dt><dd>₹{num(x.settings?.monthly_ads_cap_inr)}</dd><dt>Pre-approved templates</dt><dd>{x.settings?.preapproved_templates?.length || 0}</dd></dl>
                </Card>
                <Card title="Guided setup">
                  <ul className="space-y-1 text-sm">{setup.map(([l, ok]) => <li key={l}>{ok ? "✅" : "⬜"} {l}</li>)}</ul>
                </Card>
              </div>
            )}
            {tab === "goals" && (
              <Card title="Goals">
                {x.goals.length === 0 && <p className="mb-2 text-sm text-mute">No goals yet.</p>}
                <ul className="divide-y divide-line">{x.goals.map((g: any) => <li key={g.id} className="flex items-center gap-2 py-1.5 text-sm"><Status value={g.status} /><span className="flex-1">{g.title}</span><span className="text-xs text-mute">{g.metric} → {num(g.target)}</span>
                  {g.status === "open" && <Button variant="ghost" onClick={() => run(() => api(`/v1/goals/${g.id}`, { method: "PATCH", json: { status: "achieved" } }))}>Mark achieved</Button>}</li>)}</ul>
                <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_10rem_8rem_auto]" onSubmit={(e) => { e.preventDefault(); run(() => api(`/v1/companies/${id}/goals`, { json: { ...goal, target: goal.target ? Number(goal.target) : null } })).then(() => setGoal({ title: "", metric: "", target: "" })); }}>
                  <input aria-label="Goal title" required placeholder="Add goal…" className={inputCls} value={goal.title} onChange={(e) => setGoal({ ...goal, title: e.target.value })} />
                  <input aria-label="Metric" placeholder="Metric" className={inputCls} value={goal.metric} onChange={(e) => setGoal({ ...goal, metric: e.target.value })} />
                  <input aria-label="Target" placeholder="Target" type="number" className={inputCls} value={goal.target} onChange={(e) => setGoal({ ...goal, target: e.target.value })} />
                  <Button type="submit" variant="primary">Add goal</Button>
                </form>
              </Card>
            )}
            {tab === "kpis" && (
              <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                {x.kpis.length === 0 && <Empty title="Connect a data source to see KPIs">Or add a KPI and record observations manually via the API.</Empty>}
                {x.kpis.map((k: any) => {
                  const s = (k.series || []).map((p: any) => Number(p.v));
                  const sample = (k.series || []).some((p: any) => p.sample);
                  return <div key={k.id} className="rounded-lg border border-line bg-panel p-3"><div className="flex justify-between gap-2"><p className="text-sm font-medium">{k.name}</p>{sample && <Badge tone="warn">sample</Badge>}</div>
                    <Stat label={`latest (target ${num(k.target)} ${k.unit || ""})`} value={num(s.at(-1))} />
                    <div className="mt-2"><Sparkline values={s} width={220} height={40} label={k.name} /></div></div>;
                })}
              </div>
            )}
            {tab === "projects" && (
              <Card title="Projects">
                <ul className="divide-y divide-line">{x.projects.map((p: any) => <li key={p.id} className="flex items-center gap-2 py-1.5 text-sm"><Status value={p.status} /><Link className="flex-1 font-medium hover:underline" href={`/projects/${p.id}`}>{p.name}</Link><span className="text-xs text-mute">{p.goal}</span></li>)}</ul>
                {x.projects.length === 0 && <p className="text-sm text-mute">No projects.</p>}
                <form className="mt-3 grid gap-2 sm:grid-cols-[1fr_2fr_auto]" onSubmit={(e) => { e.preventDefault(); run(() => api("/v1/projects", { json: { company_id: id, ...proj } })).then(() => setProj({ name: "", goal: "" })); }}>
                  <input aria-label="Project name" required placeholder="Project name" className={inputCls} value={proj.name} onChange={(e) => setProj({ ...proj, name: e.target.value })} />
                  <input aria-label="Project goal" placeholder="Goal" className={inputCls} value={proj.goal} onChange={(e) => setProj({ ...proj, goal: e.target.value })} />
                  <Button type="submit" variant="primary">Create project</Button>
                </form>
              </Card>
            )}
            {tab === "memory" && <Card title="Memory summary"><p className="text-sm">{x.memory_summary?.active || 0} confirmed items · {x.memory_summary?.candidates || 0} awaiting review.</p><Link className="text-sm text-accent" href={`/memory?company_id=${id}`}>Open Memory Centre for this company</Link></Card>}
            {tab === "integrations" && (
              <Card title="Integrations">
                {x.integrations.length === 0 ? <p className="text-sm text-mute">No integrations connected. <Link className="text-accent" href="/integrations">Connect one</Link>.</p> :
                  <ul className="space-y-1 text-sm">{x.integrations.map((i: any) => <li key={i.id}><Status value={i.status} /> {i.provider} <Badge tone={i.mode === "mock" ? "warn" : "good"}>{i.mode}</Badge></li>)}</ul>}
              </Card>
            )}
          </div>
        );
      }}
    </Loadable>
  );
}
