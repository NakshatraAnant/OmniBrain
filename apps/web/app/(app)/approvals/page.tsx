"use client";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { PageHeader } from "@/components/shell";
import { ApprovalCard } from "@/components/task-view";
import { ActionClass, Button, Card, Empty, Loadable, Status } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { ago, dt } from "@/lib/format";

function Approvals() {
  const focus = useSearchParams().get("id");
  const [status, setStatus] = useState("pending");
  const a = useApi<any[]>(`/v1/approvals${qs({ status })}`, 8000);
  const [sel, setSel] = useState<string | null>(focus);
  return (
    <div>
      <PageHeader title="Approval Centre" sub="Urgent first, then by company. Every card shows the action, why, impact, reversibility, provenance and expiry." />
      <div className="mb-3 flex gap-2">{["pending", "approved", "rejected", "expired", "all"].map((s) => <Button key={s} variant={status === s ? "primary" : "default"} onClick={() => setStatus(s)}>{s}</Button>)}</div>
      <Loadable state={a} what="Approvals" rows={6} empty={(x) => (x.length === 0 ? <Empty title={status === "pending" ? "No approvals pending" : `No ${status} approvals`} /> : null)}>
        {(list) => {
          const current = list.find((x) => x.id === sel) || list[0];
          const byCompany = list.reduce<Record<string, any[]>>((m, x) => ((m[x.company_name || "Tenant"] ||= []).push(x), m), {});
          return (
            <div className="grid gap-4 lg:grid-cols-[22rem_minmax(0,1fr)]">
              <Card title={`${list.length} ${status}`}>
                {Object.entries(byCompany).map(([co, xs]) => (
                  <div key={co} className="mb-3"><p className="mb-1 text-xs font-semibold text-mute">{co}</p>
                    <ul>{xs.map((x) => (
                      <li key={x.id}><button onClick={() => setSel(x.id)} className={`w-full rounded px-2 py-1.5 text-left text-sm hover:bg-bg ${current?.id === x.id ? "bg-accent/10" : ""}`}>
                        <span className="flex items-center gap-1"><ActionClass value={x.action_class} /> <Status value={x.status} /> <span className="text-[11px] text-mute">{x.status === "pending" ? `expires ${ago(x.expires_at)}` : dt(x.decided_at)}</span></span>
                        <span className="line-clamp-2">{x.requested_action?.summary || x.kind}</span></button></li>))}</ul></div>
                ))}
              </Card>
              {current && (
                <div className="space-y-3">
                  {current.status === "pending" ? <ApprovalCard a={current} onDone={a.reload} /> : (
                    <Card title="Decision record">
                      <p className="text-sm"><Status value={current.status} /> {current.requested_action?.summary}</p>
                      <p className="mt-1 text-xs text-mute">Decided {dt(current.decided_at)} {current.decision_note ? `— “${current.decision_note}”` : ""}</p>
                      {current.decision_record && <pre className="mt-2 rounded bg-bg p-2 text-xs">{JSON.stringify(current.decision_record, null, 1)}</pre>}
                    </Card>
                  )}
                  <Card title="Context"><p className="text-sm">Task: <Link className="text-accent" href={`/tasks/${current.task_id}`}>{current.task_goal}</Link></p>
                    <p className="mt-1 text-xs text-mute">Created {dt(current.created_at)} · expires {dt(current.expires_at)} · kind {current.kind}</p>
                    <p className="mt-2 text-xs text-mute">If execution fails after approval, the failure appears on the task with its reason and a retry option.</p></Card>
                </div>
              )}
            </div>
          );
        }}
      </Loadable>
    </div>
  );
}
export default function Page() { return <Suspense><Approvals /></Suspense>; }
