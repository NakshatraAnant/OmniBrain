"use client";
import Link from "next/link";
import { use, useRef, useState } from "react";
import { PageHeader } from "@/components/shell";
import { Badge, Button, Card, Empty, ErrorCard, inputCls, Loadable, Status } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { ago, short } from "@/lib/format";

const COLUMNS = [["Queued", ["queued"]], ["Working", ["planning", "running", "verifying"]], ["Waiting", ["awaiting_approval"]], ["Done", ["done"]], ["Failed / cancelled", ["failed", "cancelled"]]] as const;

export default function ProjectWorkspace({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const p = useApi<any>(`/v1/projects/${id}`, 8000);
  const [view, setView] = useState<"board" | "list">(typeof window !== "undefined" && window.innerWidth < 768 ? "list" : "board");
  const [goal, setGoal] = useState("");
  const [decision, setDecision] = useState("");
  const [err, setErr] = useState<Error>();
  const fileRef = useRef<HTMLInputElement>(null);
  const run = async (fn: () => Promise<unknown>) => { setErr(undefined); try { await fn(); await p.reload(); } catch (e) { setErr(e as Error); } };
  return (
    <Loadable state={p} what="Project" rows={6}>
      {(x) => (
        <div className="space-y-4">
          <PageHeader title={x.name} sub={<>{x.company_name} · <Status value={x.status} /> · {x.goal || "no goal set"}</>} actions={<>
            {x.status !== "active" && <Button onClick={() => run(() => api(`/v1/projects/${id}`, { method: "PATCH", json: { status: "active" } }))}>Resume</Button>}
            {x.status === "active" && <Button onClick={() => run(() => api(`/v1/projects/${id}`, { method: "PATCH", json: { status: "paused" } }))}>Pause</Button>}
            {x.status !== "archived" && <Button variant="ghost" onClick={() => run(() => api(`/v1/projects/${id}`, { method: "PATCH", json: { status: "archived" } }))}>Archive</Button>}
          </>} />
          <ErrorCard error={err} />
          <Card title="Tasks" actions={<div className="flex gap-1"><Button variant={view === "board" ? "primary" : "ghost"} onClick={() => setView("board")}>Board</Button><Button variant={view === "list" ? "primary" : "ghost"} onClick={() => setView("list")}>List</Button></div>}>
            <form className="mb-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(() => api("/v1/tasks", { idempotent: true, json: { goal, company_id: x.company_id, project_id: id } })).then(() => setGoal("")); }}>
              <input aria-label="New task" required className={inputCls} placeholder="Create a task in this project…" value={goal} onChange={(e) => setGoal(e.target.value)} />
              <Button type="submit" variant="primary">Create task</Button>
            </form>
            {x.tasks.length === 0 ? <Empty title="Create first task" /> : view === "board" ? (
              <div className="grid gap-3 md:grid-cols-5">
                {COLUMNS.map(([label, sts]) => (
                  <div key={label} className="rounded-md bg-bg p-2"><p className="mb-2 text-xs font-medium text-mute">{label}</p>
                    {x.tasks.filter((t: any) => (sts as readonly string[]).includes(t.status)).map((t: any) => (
                      <Link key={t.id} href={`/tasks/${t.id}`} className="mb-2 block rounded border border-line bg-panel p-2 text-xs hover:border-accent"><p className="line-clamp-3">{t.goal}</p><p className="mt-1 text-mute">{ago(t.created_at)}</p></Link>))}
                  </div>
                ))}
              </div>
            ) : (
              <ul className="divide-y divide-line">{x.tasks.map((t: any) => <li key={t.id} className="flex items-center gap-2 py-1.5 text-sm"><Status value={t.status} /><Link className="flex-1 hover:underline" href={`/tasks/${t.id}`}>{t.goal}</Link><span className="text-xs text-mute">{ago(t.created_at)}</span></li>)}</ul>
            )}
          </Card>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card title={`Artifacts (${x.artifacts.length})`} actions={<>
              <input ref={fileRef} type="file" hidden onChange={async (e) => {
                const f = e.target.files?.[0]; if (!f) return;
                const fd = new FormData(); fd.set("file", f); fd.set("collection", `project.${id}`); fd.set("company_id", x.company_id); fd.set("project_id", id); fd.set("licence", "internal");
                run(() => api("/v1/documents", { method: "POST", body: fd }));
              }} />
              <Button onClick={() => fileRef.current?.click()}>Attach file</Button></>}>
              {x.artifacts.length === 0 ? <p className="text-sm text-mute">No artifacts yet — deliverables from tasks appear here.</p> :
                <ul className="space-y-1 text-sm">{x.artifacts.map((a: any) => <li key={a.id}><Badge>{a.kind}</Badge> {a.title} {a.is_draft && <Badge tone="warn">draft / unverified</Badge>} <span className="text-xs text-mute">sha256 {a.hash.slice(0, 10)} · {ago(a.created_at)}</span></li>)}</ul>}
            </Card>
            <Card title={`Decision log (${x.decisions.length})`}>
              <ul className="space-y-1 text-sm">{x.decisions.map((d: any) => <li key={d.id}><Status value={d.status} /> {d.title} {d.confidence && <Badge>{d.confidence}</Badge>} <span className="text-xs text-mute">{short(d.id)}</span></li>)}</ul>
              <form className="mt-3 flex gap-2" onSubmit={(e) => { e.preventDefault(); run(() => api("/v1/decisions", { json: { title: decision, company_id: x.company_id, project_id: id, status: "approved" } })).then(() => setDecision("")); }}>
                <input aria-label="Record decision" required className={inputCls} placeholder="Record a decision…" value={decision} onChange={(e) => setDecision(e.target.value)} />
                <Button type="submit">Record decision</Button>
              </form>
            </Card>
          </div>
        </div>
      )}
    </Loadable>
  );
}
