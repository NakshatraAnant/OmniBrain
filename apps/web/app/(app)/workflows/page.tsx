"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { ActionClass, Badge, Button, Card, Empty, ErrorCard, inputCls, Loadable, Status, useToast } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { dt } from "@/lib/format";

type Node = { id: string; type: "tool" | "task" | "gate" | "approval"; tool?: string; args?: any; goal?: string; specialist?: string; condition?: string; summary?: string };

export default function Workflows() {
  const { scope } = useScope();
  const defs = useApi<any[]>("/v1/workflows");
  const templates = useApi<any[]>("/v1/workflows/templates");
  const tools = useApi<any[]>("/v1/tools");
  const schedules = useApi<any[]>("/v1/workflows/schedules");
  const [cur, setCur] = useState<any>(null);
  const [selNode, setSelNode] = useState<string | null>(null);
  const [check, setCheck] = useState<any>(null);
  const [err, setErr] = useState<Error>();
  const [toast, show] = useToast();
  const [mobile, setMobile] = useState(false);
  useEffect(() => { setMobile(window.innerWidth < 768); }, []);
  const spec = cur?.spec || { trigger: { type: "manual" }, steps: [] as Node[] };
  const setSpec = (s: any) => setCur({ ...cur, spec: s });
  const node = spec.steps.find((n: Node) => n.id === selNode);
  const errsFor = (id: string) => (check?.validation_errors || cur?.validation_errors || []).filter((e: any) => e.node === id);
  const save = async () => {
    setErr(undefined);
    try {
      const body = { name: cur.name, company_id: cur.company_id ?? scope.companyId, description: cur.description, spec, source_playbook: cur.source_playbook };
      const r = cur.id && cur.status === "draft" ? await api<any>(`/v1/workflows/${cur.id}`, { method: "PUT", json: body }) : await api<any>("/v1/workflows", { json: body });
      setCur(r); defs.reload(); show(r.validation_errors?.length ? `Saved with ${r.validation_errors.length} validation errors` : "Saved draft", r.validation_errors?.length ? "warn" : "good");
    } catch (e) { setErr(e as Error); }
  };
  return (
    <div>
      {toast}
      <PageHeader title="Workflow Builder" sub="Trigger → steps → gates → approvals. Dry runs evaluate policy for every step with no side effects; published versions are immutable." />
      <ErrorCard error={err} />
      <div className="grid gap-4 lg:grid-cols-[16rem_minmax(0,1fr)_20rem]">
        <Card title="Workflows">
          <Loadable state={defs} what="Workflows" empty={(x) => (x.length === 0 ? <p className="text-sm text-mute">No workflows yet — start from a template.</p> : null)}>
            {(x) => <ul className="-mx-2 text-sm">{x.map((d) => <li key={d.id}><button onClick={() => { setCur(d); setCheck(null); setSelNode(null); }} className={`w-full rounded px-2 py-1 text-left hover:bg-bg ${cur?.id === d.id ? "bg-accent/10" : ""}`}>{d.name} <span className="text-xs text-mute">v{d.version}</span> <Status value={d.status} /></button></li>)}</ul>}
          </Loadable>
          <p className="mb-1 mt-4 text-xs font-semibold text-mute">Templates from the playbook library</p>
          <ul className="-mx-2 text-sm">{(templates.data || []).map((t) => <li key={t.name}><button disabled={mobile} onClick={() => { setCur({ ...t, status: "draft", company_id: scope.companyId }); setCheck(null); }} className="w-full rounded px-2 py-1 text-left hover:bg-bg disabled:opacity-50">{t.name}<p className="text-[11px] text-mute">{t.source_playbook}</p></button></li>)}</ul>
        </Card>
        <Card title={cur ? <span>{cur.name} {cur.status && <Status value={cur.status} />}</span> : "Canvas"} actions={cur && !mobile && <>
          <Button onClick={save} disabled={cur.status === "published"}>Save draft</Button>
          <Button disabled={!cur.id} onClick={async () => { setErr(undefined); try { setCheck(await api(`/v1/workflows/${cur.id}/dry-run`, { method: "POST" })); } catch (e) { setErr(e as Error); } }}>Dry run</Button>
          <Button variant="primary" disabled={!cur.id || cur.status === "published"} onClick={async () => { setErr(undefined); try { setCur(await api(`/v1/workflows/${cur.id}/publish`, { method: "POST" })); defs.reload(); schedules.reload(); show("Published", "good"); } catch (e) { setErr(e as Error); } }}>Publish version</Button>
          {cur.status === "published" && <Button onClick={async () => { try { const r = await api<any>(`/v1/workflows/${cur.id}/run`, { json: { company_id: scope.companyId } }); show(`Started task ${r.task_id.slice(0, 8)}`, "good"); } catch (e) { setErr(e as Error); } }}>Run now</Button>}
        </>}>
          {!cur ? <Empty title="Templates from playbook library">Pick a template or workflow on the left. {mobile && "The builder is view-only on mobile."}</Empty> : (
            <div className="space-y-2">
              <div className="rounded border border-dashed border-line p-2 text-sm"><b>Trigger:</b> {spec.trigger?.type}{spec.trigger?.interval_minutes ? ` every ${spec.trigger.interval_minutes} min` : ""}</div>
              <ol className="space-y-2" aria-label="Workflow steps">
                {spec.steps.map((n: Node, i: number) => {
                  const dr = check?.steps?.find((s: any) => s.node === n.id);
                  const t = tools.data?.find((x) => x.name === n.tool);
                  return (
                    <li key={n.id}>
                      <button onClick={() => setSelNode(n.id)} className={`w-full rounded-lg border p-2 text-left text-sm ${selNode === n.id ? "border-accent" : "border-line"} ${errsFor(n.id).length ? "border-bad" : ""}`}>
                        <span className="font-mono text-xs text-mute">{i + 1}. {n.id}</span> <Badge>{n.type}</Badge> {t && <ActionClass value={t.action_class} />} <span className="font-mono text-xs">{n.tool}</span> {n.goal || n.summary || n.condition}
                        {dr && <p className="mt-1 text-xs">dry run: <Status value={dr.decision.split(" ")[0]} /> {dr.reasons?.slice(-1)[0]}</p>}
                        {errsFor(n.id).map((e: any) => <p key={e.error} className="mt-1 text-xs text-bad">{e.error}</p>)}
                      </button>
                    </li>
                  );
                })}
              </ol>
              {!mobile && cur.status !== "published" && (
                <div className="flex flex-wrap gap-2">{(["tool", "task", "gate", "approval"] as const).map((ty) => (
                  <Button key={ty} variant="ghost" onClick={() => { const id = `n${spec.steps.length + 1}`; setSpec({ ...spec, steps: [...spec.steps, { id, type: ty, ...(ty === "task" ? { goal: "" } : ty === "approval" ? { summary: "Owner approval" } : ty === "gate" ? { condition: "verification_passed" } : { tool: "knowledge.search", args: { query: "" }, specialist: "research" }) }] }); setSelNode(id); }}>+ {ty} node</Button>))}</div>
              )}
              {check && <p className="text-xs text-mute">{check.side_effects}</p>}
            </div>
          )}
        </Card>
        <Card title="Inspector">
          {!cur ? <p className="text-sm text-mute">—</p> : !node ? (
            <div className="space-y-2 text-sm">
              <label className="block text-xs text-mute" htmlFor="wf-name">Name</label>
              <input id="wf-name" className={inputCls} value={cur.name || ""} disabled={cur.status === "published"} onChange={(e) => setCur({ ...cur, name: e.target.value })} />
              <label className="block text-xs text-mute" htmlFor="wf-trig">Trigger</label>
              <select id="wf-trig" className={inputCls} value={spec.trigger?.type} disabled={cur.status === "published"} onChange={(e) => setSpec({ ...spec, trigger: { type: e.target.value, interval_minutes: e.target.value === "schedule" ? 1440 : undefined } })}><option value="manual">manual</option><option value="schedule">schedule</option></select>
              {spec.trigger?.type === "schedule" && <input aria-label="Interval minutes" type="number" min={5} className={inputCls} value={spec.trigger.interval_minutes} onChange={(e) => setSpec({ ...spec, trigger: { ...spec.trigger, interval_minutes: Number(e.target.value) } })} />}
              <p className="text-xs text-mute">Select a node to edit it.</p>
            </div>
          ) : (
            <div className="space-y-2 text-sm">
              <p className="font-mono text-xs">{node.id} · {node.type}</p>
              {node.type === "tool" && <>
                <select aria-label="Tool" className={inputCls} value={node.tool} disabled={cur.status === "published"} onChange={(e) => setSpec({ ...spec, steps: spec.steps.map((n: Node) => (n.id === node.id ? { ...n, tool: e.target.value } : n)) })}>
                  {(tools.data || []).filter((t) => t.implemented).map((t) => <option key={t.name} value={t.name}>{t.name} ({t.action_class})</option>)}</select>
                <label className="block text-xs text-mute" htmlFor="node-args">Arguments (JSON)</label>
                <textarea id="node-args" rows={6} className={`${inputCls} font-mono text-xs`} disabled={cur.status === "published"} defaultValue={JSON.stringify(node.args || {}, null, 1)}
                  onBlur={(e) => { try { const a = JSON.parse(e.target.value); setSpec({ ...spec, steps: spec.steps.map((n: Node) => (n.id === node.id ? { ...n, args: a } : n)) }); } catch { setErr(new Error("Arguments must be valid JSON")); } }} />
                <input aria-label="Specialist" className={inputCls} value={node.specialist || ""} disabled={cur.status === "published"} onChange={(e) => setSpec({ ...spec, steps: spec.steps.map((n: Node) => (n.id === node.id ? { ...n, specialist: e.target.value } : n)) })} />
              </>}
              {node.type === "task" && <textarea aria-label="Task goal" rows={4} className={inputCls} value={node.goal} disabled={cur.status === "published"} onChange={(e) => setSpec({ ...spec, steps: spec.steps.map((n: Node) => (n.id === node.id ? { ...n, goal: e.target.value } : n)) })} />}
              {node.type === "approval" && <input aria-label="Approval summary" className={inputCls} value={node.summary} disabled={cur.status === "published"} onChange={(e) => setSpec({ ...spec, steps: spec.steps.map((n: Node) => (n.id === node.id ? { ...n, summary: e.target.value } : n)) })} />}
              {cur.status !== "published" && <Button variant="danger" onClick={() => { setSpec({ ...spec, steps: spec.steps.filter((n: Node) => n.id !== node.id) }); setSelNode(null); }}>Remove node</Button>}
            </div>
          )}
        </Card>
      </div>
      <Card title="Schedules" className="mt-4">
        <Loadable state={schedules} what="Schedules" empty={(x) => (x.length === 0 ? <p className="text-sm text-mute">No schedules. Publishing a workflow with a schedule trigger creates one.</p> : null)}>
          {(x) => <ul className="space-y-1 text-sm">{x.map((s) => <li key={s.id} className="flex flex-wrap items-center gap-2">{s.name} · {s.company_name} · every {s.interval_minutes} min · next {dt(s.next_run_at)} {s.paused_by_killswitch && <Badge tone="bad">paused by kill switch</Badge>}
            <Status value={s.enabled ? "active" : "disabled"} /><Button variant="ghost" onClick={async () => { await api(`/v1/workflows/schedules/${s.id}`, { method: "PATCH", json: { enabled: !s.enabled } }); schedules.reload(); }}>{s.enabled ? "Disable" : "Enable"}</Button></li>)}</ul>}
        </Loadable>
        <p className="mt-2 text-xs text-mute">Scheduled actions exceeding 3× their usual volume pause for review (anomaly guard). See <Link className="text-accent" href="/activity">Agent Activity</Link>.</p>
      </Card>
    </div>
  );
}
