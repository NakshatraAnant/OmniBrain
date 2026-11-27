"use client";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { Badge, Button, Card, Confirm, Empty, ErrorCard, inputCls, Loadable, Status, Table, Td, Tabs, useToast } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { ago, dt, num } from "@/lib/format";

function Memory() {
  const { scope, companies } = useScope();
  const initialTab = useSearchParams().get("tab") || "items";
  const [tab, setTab] = useState(initialTab);
  const [f, setF] = useState({ scope: "", status: "", q: "", company: "current" });
  const company = f.company === "current" ? scope.companyId : f.company === "all" ? null : f.company;
  const items = useApi<any[]>(`/v1/memory${qs({ scope: f.scope, status: tab === "review" ? "candidate" : f.status, q: f.q, company_id: company })}`, 8000);
  const decisions = useApi<any[]>(`/v1/decisions${qs({ company_id: company })}`);
  const preds = useApi<any>(`/v1/predictions${qs({ company_id: company })}`);
  const [edit, setEdit] = useState<any>(null);
  const [del, setDel] = useState<any>(null);
  const [add, setAdd] = useState({ statement: "", scope: "company", kind: "fact" });
  const [toast, show] = useToast();
  const [err, setErr] = useState<Error>();
  const act = async (fn: () => Promise<unknown>, m: string) => { setErr(undefined); try { await fn(); show(m, "good"); items.reload(); } catch (e) { setErr(e as Error); } };
  const confTone = (c: string) => (c === "confirmed" ? "good" : c === "likely" ? "accent" : "warn");
  return (
    <div>
      {toast}
      <PageHeader title="Memory Centre" sub="Inspect and control what OMNIBRAIN remembers. Conversation text is never auto-confirmed: extracted items wait for your review." actions={
        <Button onClick={async () => { const r = await api<any>(`/v1/memory/export${qs({ company_id: company })}`); const b = new Blob([JSON.stringify(r, null, 1)], { type: "application/json" });
          const a = document.createElement("a"); a.href = URL.createObjectURL(b); a.download = "omnibrain-memory.json"; a.click(); }}>Export</Button>} />
      <ErrorCard error={err} />
      <Tabs value={tab} onChange={setTab} tabs={[{ id: "items", label: "Memory items" }, { id: "review", label: "Review queue" }, { id: "decisions", label: "Decision records" }, { id: "predictions", label: "Prediction ledger" }]} />
      {(tab === "items" || tab === "review") && (
        <div className="mt-3 space-y-3">
          <div className="flex flex-wrap gap-2" role="group" aria-label="Filters">
            <select aria-label="Company filter" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={f.company} onChange={(e) => setF({ ...f, company: e.target.value })}>
              <option value="current">Current company</option><option value="all">All scopes</option>{companies.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
            <select aria-label="Scope filter" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={f.scope} onChange={(e) => setF({ ...f, scope: e.target.value })}>
              <option value="">All scopes</option><option value="user">User</option><option value="company">Company</option><option value="project">Project</option></select>
            {tab === "items" && <select aria-label="Status filter" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}>
              <option value="">Any status</option><option value="active">Active</option><option value="candidate">Candidate</option><option value="superseded">Superseded</option><option value="rejected">Rejected</option></select>}
            <input aria-label="Search memory" className={`${inputCls} max-w-xs`} placeholder="Search statements…" value={f.q} onChange={(e) => setF({ ...f, q: e.target.value })} />
          </div>
          {tab === "items" && (
            <form className="flex flex-wrap gap-2" onSubmit={(e) => { e.preventDefault(); act(() => api("/v1/memory", { json: { ...add, company_id: add.scope === "user" ? null : scope.companyId } }), "Remembered (confirmed, owner-stated)").then(() => setAdd({ ...add, statement: "" })); }}>
              <input aria-label="New memory statement" required className={`${inputCls} flex-1`} placeholder="Tell OMNIBRAIN something to remember (one atomic fact)…" value={add.statement} onChange={(e) => setAdd({ ...add, statement: e.target.value })} />
              <select aria-label="Memory scope" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={add.scope} onChange={(e) => setAdd({ ...add, scope: e.target.value })}><option value="company">this company</option><option value="user">me (all companies)</option></select>
              <select aria-label="Memory kind" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={add.kind} onChange={(e) => setAdd({ ...add, kind: e.target.value })}>{["fact", "metric", "preference", "policy", "lesson"].map((k) => <option key={k}>{k}</option>)}</select>
              <Button type="submit" variant="primary">Remember</Button>
            </form>
          )}
          <Loadable state={items} what="Memory" rows={6} empty={(x) => (x.length === 0 ? <Empty title={tab === "review" ? "Review queue is empty" : "Nothing remembered yet"} /> : null)}>
            {(x) => (
              <>
                <div className="hidden md:block">
                  <Table head={["Statement", "Scope", "Source", "Confidence", "Status", "Review", ""]} caption="Memory items">
                    {x.map((m) => (
                      <tr key={m.id}>
                        <Td className="max-w-md">{edit?.id === m.id ? (
                          <form className="flex gap-1" onSubmit={(e) => { e.preventDefault(); act(() => api(`/v1/memory/${m.id}`, { method: "PATCH", json: { statement: edit.statement }, headers: { "If-Match": String(m.version) } }), "Corrected — new version supersedes the old").then(() => setEdit(null)); }}>
                            <input aria-label="Edit statement" className={inputCls} value={edit.statement} onChange={(e) => setEdit({ ...edit, statement: e.target.value })} /><Button type="submit">Save</Button></form>
                        ) : <>{m.statement}<p className="text-[11px] text-mute">{m.kind} · {m.memory_type} · v{m.version}</p></>}</Td>
                        <Td className="text-xs">{m.scope}{m.company_name ? ` · ${m.company_name}` : ""}</Td>
                        <Td className="text-xs">{m.source_type}<p className="break-all text-[11px] text-mute">{m.source_ref}</p></Td>
                        <Td><Badge tone={confTone(m.confidence)}>{m.confidence}</Badge></Td>
                        <Td><Status value={m.expired ? "expired" : m.status} /></Td>
                        <Td className="text-xs">{m.review_due ? <Badge tone="warn">due</Badge> : dt(m.review_at)}</Td>
                        <Td className="whitespace-nowrap">
                          {m.status === "candidate" && <><Button variant="ghost" onClick={() => act(() => api(`/v1/memory/${m.id}/review`, { json: { action: "confirm" } }), "Confirmed")}>Confirm</Button>
                            <Button variant="ghost" onClick={() => act(() => api(`/v1/memory/${m.id}/review`, { json: { action: "reject" } }), "Rejected")}>Reject</Button></>}
                          {["active", "candidate"].includes(m.status) && <Button variant="ghost" onClick={() => setEdit({ id: m.id, statement: m.statement })}>Edit</Button>}
                          <Button variant="ghost" onClick={() => setDel(m)}>Delete</Button>
                        </Td>
                      </tr>
                    ))}
                  </Table>
                </div>
                <ul className="space-y-2 md:hidden">{x.map((m) => (
                  <li key={m.id} className="rounded-lg border border-line bg-panel p-3 text-sm"><p>{m.statement}</p><p className="mt-1 text-xs text-mute">{m.scope} · <Badge tone={confTone(m.confidence)}>{m.confidence}</Badge> · {ago(m.updated_at)}</p>
                    <div className="mt-2 flex gap-2">{m.status === "candidate" && <Button onClick={() => act(() => api(`/v1/memory/${m.id}/review`, { json: { action: "confirm" } }), "Confirmed")}>Confirm</Button>}<Button onClick={() => setDel(m)}>Delete</Button></div></li>))}</ul>
              </>
            )}
          </Loadable>
        </div>
      )}
      {tab === "decisions" && (
        <div className="mt-3"><Loadable state={decisions} what="Decisions" empty={(x) => (x.length === 0 ? <Empty title="No decision records yet">Decision tasks and the Project Workspace record decisions here.</Empty> : null)}>
          {(x) => <Table head={["Decision", "Status", "Confidence", "Uncertainty", "Reversibility", "Predictions", "Created"]}>{x.map((d) => (
            <tr key={d.id}><Td className="max-w-md">{d.title}<p className="text-[11px] text-mute">{d.company_name}{d.what_would_change ? ` · would change if: ${d.what_would_change}` : ""}</p></Td><Td><Status value={d.status} /></Td>
              <Td>{d.confidence ? <Badge>{d.confidence}</Badge> : "—"}<p className="text-[11px] text-mute">{d.confidence_reason}</p></Td><Td className="text-xs">{d.uncertainty_type || "—"} · grade {d.evidence_grade || "—"}</Td>
              <Td className="text-xs">{d.reversibility || "—"}</Td><Td>{d.predictions}</Td><Td className="text-xs">{dt(d.created_at)}</Td>
              <Td>{d.status === "proposed" && <Button variant="ghost" onClick={async () => { await api(`/v1/decisions/${d.id}`, { method: "PATCH", json: { status: "approved" } }); decisions.reload(); }}>Approve</Button>}</Td></tr>))}</Table>}
        </Loadable></div>
      )}
      {tab === "predictions" && (
        <div className="mt-3"><Loadable state={preds} what="Prediction ledger">
          {(x) => (
            <div className="space-y-3">
              <Card title="Calibration (CAL-001)"><p className="text-sm">{x.calibration.resolved} resolved · {x.calibration.open} open · Brier {x.calibration.brier ?? "—"} · 80% interval coverage {num((x.calibration.coverage_by_level["0.80"]?.coverage ?? null) as any)}
                {" "}<Status value={x.calibration.cal001_pass === null ? "unverified" : x.calibration.cal001_pass ? "passed" : "failed"} /></p><p className="text-xs text-mute">{x.calibration.note}</p></Card>
              {x.items.length === 0 ? <Empty title="No predictions yet">Decisions with expected outcomes (value, low, high, horizon) populate the ledger.</Empty> : (
                <Table head={["Metric", "Decision", "Predicted (range)", "Horizon", "Actual", "In interval", ""]}>{x.items.map((p: any) => (
                  <tr key={p.id}><Td>{p.metric}</Td><Td className="text-xs">{p.decision_title}</Td><Td>{num(p.value)} ({num(p.low)}–{num(p.high)})</Td><Td className="text-xs">{p.horizon_date}</Td>
                    <Td>{p.actual === null ? "—" : num(p.actual)}</Td><Td>{p.in_interval === null ? "—" : p.in_interval ? "yes" : "no"}</Td>
                    <Td>{p.status === "open" && <ResolveButton id={p.id} onDone={preds.reload} />}</Td></tr>))}</Table>
              )}
            </div>
          )}
        </Loadable></div>
      )}
      <Confirm open={!!del} danger title="Delete memory item?" confirmText="Delete" onCancel={() => setDel(null)}
        body={<>“{del?.statement}” and all its versions are removed from retrieval now; the deletion job hard-deletes the rows and embeddings within 24 hours and writes a deletion certificate (without content) to the audit log.</>}
        onConfirm={() => { const id = del.id; setDel(null); act(() => api(`/v1/memory/${id}`, { method: "DELETE" }), "Deleted — propagation job scheduled"); }} />
    </div>
  );
}

function ResolveButton({ id, onDone }: { id: string; onDone: () => void }) {
  const [v, setV] = useState("");
  return <form className="flex gap-1" onSubmit={async (e) => { e.preventDefault(); await api(`/v1/predictions/${id}/resolve`, { json: { actual: Number(v) } }); onDone(); }}>
    <input aria-label="Actual value" type="number" step="any" className="w-24 rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={v} onChange={(e) => setV(e.target.value)} /><Button type="submit">Resolve</Button></form>;
}

export default function Page() { return <Suspense><Memory /></Suspense>; }
