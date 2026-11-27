"use client";
import Link from "next/link";
import { useState } from "react";
import { PageHeader } from "@/components/shell";
import { ActionClass, Badge, Button, Card, Empty, ErrorCard, Loadable, ModeBadge, Status } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { ago } from "@/lib/format";

export default function Activity() {
  const [ac, setAc] = useState("");
  const [sp, setSp] = useState("");
  const a = useApi<any>(`/v1/activity${qs({ action_class: ac, specialist: sp })}`, 3000);
  const [err, setErr] = useState<Error>();
  return (
    <div>
      <PageHeader title="Agent Activity" sub="Running now → recent tool calls → anomalies. Streams every 3 s." />
      <div className="mb-3 flex flex-wrap gap-2">
        <select aria-label="Action class filter" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={ac} onChange={(e) => setAc(e.target.value)}>
          <option value="">All action classes</option>{["C0", "C1", "C2", "C3", "C4", "C5", "C6", "C7", "C8"].map((c) => <option key={c}>{c}</option>)}</select>
        <select aria-label="Specialist filter" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={sp} onChange={(e) => setSp(e.target.value)}>
          <option value="">All specialists</option>{["orchestrator", "strategy", "growth", "revenue", "finance", "operations", "engineering", "product", "analytics", "people", "negotiation", "research", "legal", "delivery", "critic"].map((s) => <option key={s}>{s}</option>)}</select>
      </div>
      <ErrorCard error={err} />
      <Loadable state={a} what="Activity feed" rows={10}>
        {(x) => (
          <div className="grid gap-4 lg:grid-cols-3">
            <Card title={`Running now (${x.running.length})`}>
              {x.running.length === 0 ? <p className="text-sm text-mute">Nothing running.</p> : (
                <ul className="space-y-2">{x.running.map((r: any) => (
                  <li key={r.id} className="text-sm"><Status value={r.status} /> <span className="font-mono text-xs">{r.workflow}</span> {r.wait_reason && <Badge>{r.wait_reason}</Badge>}
                    <p className="line-clamp-2 text-xs text-mute">{r.goal}</p>
                    <div className="mt-1 flex gap-2">
                      {["pending", "waiting"].includes(r.status) && <Button variant="ghost" onClick={async () => { try { await api(`/v1/workflow-runs/${r.id}/pause`, { method: "POST" }); a.reload(); } catch (e) { setErr(e as Error); } }}>Pause agent</Button>}
                      {r.status === "paused" && r.wait_reason === "paused_by_owner" && <Button variant="ghost" onClick={async () => { await api(`/v1/workflow-runs/${r.id}/resume`, { method: "POST" }); a.reload(); }}>Resume</Button>}
                      {r.task_id && <Link className="text-xs text-accent" href={`/tasks/${r.task_id}`}>Open trace</Link>}
                    </div></li>))}</ul>
              )}
            </Card>
            <Card title="Recent tool activity" className="lg:col-span-2">
              {x.feed.length === 0 ? <Empty title="No activity" /> : (
                <ul className="divide-y divide-line">{x.feed.map((f: any) => (
                  <li key={f.id} className="flex flex-wrap items-center gap-2 py-1.5 text-sm">
                    <ActionClass value={f.action_class} /><span className="font-mono text-xs">{f.tool}</span><Badge>{f.specialist_id}</Badge>
                    <Status value={f.policy_decision} /><Status value={f.result_status} /><ModeBadge mode={f.mode} />
                    <span className="flex-1 truncate text-xs text-mute">{f.task_goal}</span>
                    <span className="text-xs text-mute">{ago(f.created_at)}</span>
                    {f.task_id && <Link className="text-xs text-accent" href={`/tasks/${f.task_id}`}>trace</Link>}
                  </li>))}</ul>
              )}
            </Card>
            <Card title="Anomalies" className="lg:col-span-3">
              {x.anomalies.length === 0 && x.denied.length === 0 ? <p className="text-sm text-mute">No anomalies (no tool above 3× its hourly average; no policy denials).</p> : (
                <ul className="space-y-1 text-sm">
                  {x.anomalies.map((n: any) => <li key={n.tool}><Badge tone="warn">volume</Badge> {n.tool}: {n.last_hour} calls in the last hour vs {n.hourly_avg}/h average</li>)}
                  {x.denied.map((d: any, i: number) => <li key={i}><Badge tone="bad">denied</Badge> <ActionClass value={d.action_class} /> {d.tool} by {d.specialist_id} — {d.policy_reasons?.at(-1)} <span className="text-xs text-mute">{ago(d.created_at)}</span></li>)}
                </ul>
              )}
            </Card>
          </div>
        )}
      </Loadable>
    </div>
  );
}
