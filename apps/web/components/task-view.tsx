"use client";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, ApiError, useApi } from "@/lib/api";
import { ago, dt, md, short, usd } from "@/lib/format";
import { stepUp } from "@/lib/webauthn";
import { Icon } from "./icons";
import { ActionClass, Badge, Button, Card, cx, ErrorCard, inputCls, LiveRegion, ModeBadge, Skeleton, Status } from "./ui";

type Ev = { id: number; type: string; data: any; at: string };

/** Subscribes to /v1/tasks/{id}/events (SSE). EventSource re-sends Last-Event-ID automatically on reconnect. */
export function useTaskEvents(taskId: string | null): { events: Ev[]; connected: boolean } {
  const [events, setEvents] = useState<Ev[]>([]);
  const [connected, setConnected] = useState(false);
  useEffect(() => {
    setEvents([]);
    if (!taskId) return;
    const es = new EventSource(`/api/v1/tasks/${taskId}/events`);
    const seen = new Set<number>();
    const onMsg = (e: MessageEvent) => {
      const id = Number(e.lastEventId);
      if (!id || seen.has(id)) return;
      seen.add(id);
      try { const p = JSON.parse(e.data); setEvents((x) => [...x, { id, type: p.type, data: p.data, at: p.at }]); } catch { /* ignore malformed */ }
    };
    for (const t of ["queued", "status", "plan", "tool_call", "step_done", "approval_required", "approval_decided", "verify", "done", "error", "cancelling", "cancelled"])
      es.addEventListener(t, onMsg as EventListener);
    es.onopen = () => setConnected(true);
    es.addEventListener("end", () => { setConnected(false); es.close(); });
    es.onerror = () => setConnected(false);
    return () => es.close();
  }, [taskId]);
  return { events, connected };
}

const STAGES = ["queued", "planning", "awaiting_approval", "running", "verifying", "done"];

export function TaskView({ taskId, onRetried }: { taskId: string; onRetried?: (id: string) => void }) {
  const task = useApi<any>(`/v1/tasks/${taskId}`);
  const { events, connected } = useTaskEvents(taskId);
  const reloadRef = useRef(task.reload);
  reloadRef.current = task.reload;
  useEffect(() => { if (events.length) reloadRef.current(); }, [events.length]);
  const [busy, setBusy] = useState<string>();
  const [err, setErr] = useState<Error>();
  const [showTrace, setShowTrace] = useState(false);
  const t = task.data;
  const status: string = t?.status || "queued";
  const plan = t?.plan || events.find((e) => e.type === "plan")?.data?.plan;
  const routing = events.find((e) => e.type === "plan")?.data?.routing;
  const res = t?.result || {};
  const verify = res.verification || events.filter((e) => e.type === "verify").at(-1)?.data;
  const act = async (name: string, fn: () => Promise<unknown>) => {
    setBusy(name); setErr(undefined);
    try { await fn(); await task.reload(); } catch (e) { setErr(e as Error); } finally { setBusy(undefined); }
  };
  if (task.error && !t) return <ErrorCard error={task.error} retry={task.reload} what="Could not load task" />;
  if (!t) return <Skeleton rows={6} />;
  const terminal = ["done", "failed", "cancelled"].includes(status);
  const pending = (t.approvals || []).filter((a: any) => a.status === "pending");
  return (
    <div className="space-y-3">
      <LiveRegion message={`Task status ${status}`} />
      <div className="surface animate-in p-4 sm:p-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <p className="text-[11.5px] text-mute">{t.company_name} · {dt(t.created_at)} · task <span className="font-mono">{short(t.id)}</span></p>
            <p className="mt-1 whitespace-pre-wrap text-[16px] font-semibold leading-snug tracking-[-0.01em]">{t.goal}</p>
          </div>
          <div className="flex items-center gap-2">
            <Status value={status} />
            {res.model_mode && <ModeBadge mode={res.model_mode} />}
            <span className={cx("h-2 w-2 rounded-full", connected ? "live-dot bg-good" : "bg-line-strong")} title={connected ? "live stream connected" : "stream idle"} />
          </div>
        </div>
        <ol className="mt-4 flex flex-wrap items-center gap-y-2" aria-label="Task lifecycle">
          {STAGES.map((s, n) => {
            const idx = STAGES.indexOf(status), me = STAGES.indexOf(s);
            const reached = status === "done" || (idx >= 0 && me <= idx);
            const now = s === status && status !== "done";
            return (
              <li key={s} className="flex items-center">
                {n > 0 && <span aria-hidden className={cx("mx-1.5 h-px w-4 sm:w-6", reached ? "bg-accent/60" : "bg-line-strong")} />}
                <span className={cx("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-medium",
                  now ? "brand-gradient border-transparent text-white shadow-glow" : reached ? "border-accent/30 bg-accent/10 text-accent" : "border-line text-mute")}>
                  {reached && !now ? <Icon name="check" size={11} /> : <span aria-hidden className={cx("h-1.5 w-1.5 rounded-full", now ? "animate-pulse bg-white" : "bg-line-strong")} />}
                  {s.replace("_", " ")}
                </span>
              </li>
            );
          })}
          {["failed", "cancelled"].includes(status) && <li className="ml-2 rounded-full bg-bad px-2.5 py-0.5 text-[11px] font-medium text-white">{status}{t.status_reason ? `: ${t.status_reason}` : ""}</li>}
        </ol>
        <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-line pt-3">
          {!terminal && <Button variant="danger" busy={busy === "cancel"} onClick={() => act("cancel", () => api(`/v1/tasks/${taskId}/cancel`, { json: { reason: "stopped from Command Center" } }))}>Stop task</Button>}
          {["failed", "cancelled"].includes(status) && <Button busy={busy === "retry"} onClick={() => act("retry", async () => { const r = await api<any>(`/v1/tasks/${taskId}/retry`, { method: "POST" }); onRetried?.(r.task_id); })}>Retry</Button>}
          <Button variant="ghost" onClick={() => setShowTrace((v) => !v)}>{showTrace ? "Hide" : "Show"} work (trace)</Button>
          <Link className="text-[13px] font-medium text-accent underline-offset-2 hover:underline" href={`/tasks/${taskId}`}>Open task page</Link>
          <span className="ml-auto text-xs text-mute">cost <b className="font-semibold text-ink tabular-nums">{usd(t.cost_usd)}</b> of {usd(Number(t.budget_usd), 2)} · autonomy ≤ {t.autonomy_max}</span>
        </div>
        <ErrorCard error={err} />
      </div>

      {pending.map((a: any) => <ApprovalCard key={a.id} a={a} onDone={task.reload} />)}

      {plan && (
        <Card title={<span>Plan <span className="font-normal text-mute">· {plan.summary}</span></span>} actions={<Badge>{plan.planner || "model"}</Badge>}>
          {routing && <p className="mb-2 text-xs text-mute">Routing: owner <b className="text-ink">{routing.owner}</b>{routing.contributors?.length ? `, contributors ${routing.contributors.join(", ")}` : ""} — {routing.rationale?.slice(0, 2).join("; ")}</p>}
          <ol className="relative space-y-2 before:absolute before:bottom-3 before:left-[11px] before:top-3 before:w-px before:bg-line">
            {plan.steps.map((s: any, i: number) => {
              const step = (t.steps || []).find((x: any) => x.seq === i + 1);
              return (
                <li key={s.id} className="relative flex flex-wrap items-center gap-2 text-sm">
                  <span className={cx("relative z-[1] grid h-6 w-6 place-items-center rounded-full border text-[11px] font-semibold",
                    step?.status === "done" ? "border-good/40 bg-good/10 text-good" : step?.status === "failed" ? "border-bad/40 bg-bad/10 text-bad" : "border-line bg-panel text-mute")}>{i + 1}</span>
                  <Status value={step?.status || "pending"} />
                  <ActionClass value={s.action_class} />
                  <span className="font-mono text-xs">{s.tool || s.kind}</span>
                  <span className="text-mute">{s.purpose}</span>
                  <Badge>{s.specialist}</Badge>
                  {step?.error && <span className="text-xs text-bad">{step.error}</span>}
                </li>
              );
            })}
          </ol>
        </Card>
      )}

      {!plan && !terminal && <Card title="Planning"><Skeleton rows={4} /></Card>}

      {res.answer_markdown && (
        <Card title="Deliverable" actions={<>
          {verify && <Status value={verify.passed ? "verified" : "failed"} />}
          {res.confidence && <Badge tone={res.confidence.label === "High" ? "good" : res.confidence.label === "Medium" ? "accent" : "warn"}>confidence {res.confidence.label}</Badge>}
        </>}>
          <div className="prose-ob text-sm" dangerouslySetInnerHTML={{ __html: md(res.answer_markdown) }} />
          {res.confidence?.reason && <p className="mt-2 text-xs text-mute">Confidence reason: {res.confidence.reason}</p>}
          {res.limitations?.map((l: string) => <p key={l} className="mt-2 rounded-lg border border-warn/30 bg-warn/[.07] px-2.5 py-1.5 text-xs text-warn">{l}</p>)}
          {res.sources?.length > 0 && (
            <details className="mt-3" open>
              <summary className="cursor-pointer text-sm font-semibold">Sources ({res.sources.length})</summary>
              <ul className="mt-2 grid gap-1.5">
                {res.sources.map((s: any) => (
                  <li key={s.label} className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-xs">
                    <span className="font-mono text-accent">[{s.label}]</span> {s.title} › <span className="text-mute">{s.section_path || "—"}</span>{" "}
                    <Badge tone={s.credibility <= "B" ? "good" : "warn"}>grade {s.credibility}</Badge> <Status value={s.freshness} />
                    <span className="text-mute"> · chunk {short(s.chunk_id)} · {s.licence}</span>
                  </li>
                ))}
              </ul>
            </details>
          )}
          {res.computations?.length > 0 && (
            <details className="mt-2">
              <summary className="cursor-pointer text-sm font-semibold">Computations ({res.computations.length}) — every number traced to a sandbox run</summary>
              {res.computations.map((c: any) => (
                <div key={c.execution_id} className="mt-2 rounded-lg border border-line bg-panel-2 p-2.5 text-xs">
                  <p><b>{c.label}</b> · <span className="font-mono">{c.calculator}</span> · execution {short(c.execution_id)} · code sha256 {c.code_sha256?.slice(0, 12)}</p>
                  <pre className="mt-1 overflow-x-auto whitespace-pre-wrap text-[11px] text-mute">{JSON.stringify(c.params)}</pre>
                </div>
              ))}
            </details>
          )}
          {verify && (
            <details className="mt-2">
              <summary className="cursor-pointer text-sm font-semibold">Verification ({verify.checks?.filter((c: any) => c.passed === false).length || 0} failed checks){res.revised ? " · revised once" : ""}</summary>
              <ul className="mt-1 space-y-0.5 text-xs">
                {verify.checks?.map((c: any) => <li key={c.id}><Status value={c.passed === false ? "failed" : "passed"} /> <span className="font-mono">{c.id}</span> — {c.detail}</li>)}
                {verify.critic && <li className="text-mute">Critic: {verify.critic.mode} · {verify.critic.issues?.length || 0} issues</li>}
              </ul>
            </details>
          )}
          {res.artifact_id && <p className="mt-3 border-t border-line pt-2 font-mono text-[11px] text-mute">Artifact {short(res.artifact_id)} · sha256 {res.artifact_hash?.slice(0, 16)}{res.decision_id ? ` · decision record ${short(res.decision_id)}` : ""}{res.memory_candidates?.length ? ` · ${res.memory_candidates.length} memory candidate(s) for review` : ""}</p>}
        </Card>
      )}

      {res.failure && (
        <div role="alert" className="animate-in rounded-xl border border-bad/30 bg-bad/[.06] p-4 text-sm">
          <p className="font-medium text-bad">Task {status}: {res.failure.reason}</p>
          {res.failure.escalation && <>
            <p className="mt-1 text-xs">Attempted: {res.failure.escalation.attempted} · state: {res.failure.escalation.state}</p>
            <ul className="mt-1 list-disc pl-5 text-xs">{res.failure.escalation.failed_checks?.map((c: any) => <li key={c.id}>{c.id}: {c.detail}</li>)}</ul>
            <p className="mt-1 text-xs">Options: {res.failure.escalation.options?.join(" · ")}</p>
          </>}
          {res.failure.error && <p className="mt-1 text-xs">{res.failure.error}</p>}
        </div>
      )}

      {showTrace && <Trace taskId={taskId} events={events} />}
    </div>
  );
}

export function ApprovalCard({ a, onDone }: { a: any; onDone?: () => void }) {
  const [busy, setBusy] = useState<string>();
  const [err, setErr] = useState<Error>();
  const [note, setNote] = useState("");
  const decide = async (decision: string, modification?: any) => {
    setBusy(decision); setErr(undefined);
    try {
      try { await api(`/v1/approvals/${a.id || a.approval_id}/decide`, { json: { decision, note: note || undefined, modification } }); }
      catch (e) {
        if (e instanceof ApiError && e.code === "step_up_required") { await stepUp(); await api(`/v1/approvals/${a.id || a.approval_id}/decide`, { json: { decision, note, modification } }); }
        else throw e;
      }
      onDone?.();
    } catch (e) { setErr(e as Error); } finally { setBusy(undefined); }
  };
  const ra = a.requested_action || {};
  const im = a.impact || {};
  return (
    <div className="animate-in relative overflow-hidden rounded-xl border border-warn/40 bg-panel p-4 shadow-soft" role="region" aria-label="Approval required">
      <span aria-hidden className="absolute inset-y-0 left-0 w-1 bg-warn" />
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="warn">Approval required</Badge><ActionClass value={a.action_class} />
        <span className="font-mono text-xs">{ra.tool || a.kind}</span>
        <span className="ml-auto text-xs text-mute">expires {ago(a.expires_at)}</span>
      </div>
      <dl className="mt-3 grid gap-x-4 gap-y-1.5 text-sm sm:grid-cols-[8rem_1fr]">
        <dt className="text-mute">What</dt><dd>{ra.summary}</dd>
        <dt className="text-mute">Why</dt><dd>{a.why}</dd>
        <dt className="text-mute">Impact</dt><dd>{im.amount_inr ? `₹${Number(im.amount_inr).toLocaleString("en-IN")} · ` : ""}{im.external ? "external / irreversible effect" : "internal"}{im.recipients ? ` · recipients ${im.recipients.join(", ")}` : ""}</dd>
        <dt className="text-mute">Reversibility</dt><dd>{a.reversibility}</dd>
        <dt className="text-mute">Provenance</dt><dd className="text-xs">{a.provenance?.requested_by} · plan step {a.provenance?.plan_step} · rules {a.provenance?.policy_rules?.join(", ")}{a.provenance?.influenced_by_untrusted_content ? " · ⚠ influenced by untrusted content" : ""}</dd>
        {ra.args && <><dt className="text-mute">Arguments</dt><dd><pre className="overflow-x-auto whitespace-pre-wrap rounded-lg border border-line bg-bg-2 p-2 font-mono text-[11px]">{JSON.stringify(ra.args, null, 1)}</pre></dd></>}
      </dl>
      <input aria-label="Decision note" placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} className={cx(inputCls, "mt-3")} />
      <div className="mt-3 flex flex-wrap gap-2">
        <Button variant="primary" busy={busy === "approve"} onClick={() => decide("approve")}>Approve</Button>
        <Button variant="danger" busy={busy === "reject"} onClick={() => decide("reject")}>Reject</Button>
        {ra.plan && <PlanEditor plan={ra.plan} onApprove={(plan) => decide("modify", { plan })} />}
      </div>
      <ErrorCard error={err} what="Decision failed" />
    </div>
  );
}

function PlanEditor({ plan, onApprove }: { plan: any; onApprove: (p: any) => void }) {
  const [open, setOpen] = useState(false);
  const [steps, setSteps] = useState<any[]>(plan.steps);
  if (!open) return <Button onClick={() => setOpen(true)}>Edit plan…</Button>;
  return (
    <div className="mt-2 w-full space-y-1.5 rounded-xl border border-line bg-panel-2 p-3">
      {steps.map((s, i) => (
        <div key={s.id} className="flex items-center gap-2 text-sm">
          <span className="font-mono text-xs">{s.id}</span>
          <input aria-label={`Purpose of step ${s.id}`} className={cx(inputCls, "flex-1 py-1")} value={s.purpose}
            onChange={(e) => setSteps(steps.map((x, j) => (j === i ? { ...x, purpose: e.target.value } : x)))} />
          {s.kind !== "draft" && s.kind !== "verify" && <Button variant="ghost" onClick={() => setSteps(steps.filter((_, j) => j !== i).map((x) => ({ ...x, depends_on: x.depends_on.filter((d: string) => d !== s.id) })))}>Remove</Button>}
        </div>
      ))}
      <Button variant="primary" onClick={() => onApprove({ ...plan, steps })}>Approve edited plan</Button>
    </div>
  );
}

function Trace({ taskId, events }: { taskId: string; events: Ev[] }) {
  const tr = useApi<any>(`/v1/tasks/${taskId}/trace`);
  return (
    <Card title="Execution trace">
      {!tr.data ? <Skeleton /> : (
        <div className="space-y-3 text-xs">
          <div>
            <p className="font-semibold">Spans ({tr.data.spans.length})</p>
            <ul className="mt-1 space-y-0.5 font-mono">{tr.data.spans.map((s: any) => <li key={s.span_id}><Status value={s.status} /> {s.name} <span className="text-mute">{s.duration_ms}ms · trace {s.trace_id.slice(0, 8)}</span></li>)}</ul>
          </div>
          <div>
            <p className="font-medium">Tool calls ({tr.data.tool_calls.length})</p>
            <ul className="mt-1 space-y-0.5">{tr.data.tool_calls.map((c: any) => <li key={c.id}><ActionClass value={c.action_class} /> <span className="font-mono">{c.tool}</span> · policy <Status value={c.policy_decision} /> · result <Status value={c.result_status} /> <ModeBadge mode={c.mode} /> <span className="text-mute">{c.latency_ms ?? "—"}ms · {c.policy_rule_ids?.join(", ")}</span></li>)}</ul>
          </div>
          <div>
            <p className="font-medium">Model calls ({tr.data.model_calls.length})</p>
            <ul className="mt-1 space-y-0.5">{tr.data.model_calls.map((m: any) => <li key={m.id}><span className="font-mono">{m.task_class}</span> · {m.provider}:{m.model} <ModeBadge mode={m.mode} /> · {m.input_tokens}+{m.output_tokens} tok · {usd(m.cost_usd, 6)}</li>)}</ul>
          </div>
          <div>
            <p className="font-medium">Durable activities ({tr.data.activities.length})</p>
            <ul className="mt-1 grid gap-0.5 sm:grid-cols-2 font-mono">{tr.data.activities.map((a: any) => <li key={a.activity_key}><Status value={a.status} /> {a.activity_key}{a.attempts > 1 ? ` ×${a.attempts}` : ""}</li>)}</ul>
          </div>
          <div>
            <p className="font-medium">Event stream ({events.length})</p>
            <ul className="mt-1 max-h-48 overflow-y-auto font-mono">{events.map((e) => <li key={e.id}>#{e.id} {e.type} <span className="text-mute">{JSON.stringify(e.data).slice(0, 120)}</span></li>)}</ul>
          </div>
        </div>
      )}
    </Card>
  );
}
