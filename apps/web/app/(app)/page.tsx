"use client";
import { useEffect, useRef, useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { TaskView } from "@/components/task-view";
import { Icon } from "@/components/icons";
import { Badge, Button, Card, controlCls, cx, ErrorCard, Skeleton, Status } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { ago } from "@/lib/format";

const STARTERS: Record<string, string[]> = {
  food_d2c: ["Should we open a second kitchen? Capital ₹12 lakh, payback target 18 months.", "Our contribution margin is 38%. What is the break-even ROAS?",
    "Why did weekly orders decline over the last month?", "Create a paused Meta campaign draft named Diwali prospecting with ₹5000 per day for sales"],
  saas_b2b: ["Build a reverse funnel for ₹1.2 crore new ACV with ₹6 lakh deals", "We have cash of ₹3 crore and burn of ₹25 lakh per month. What is our runway?",
    "Write a PRD outline for vendor onboarding", "What does the blueprint say about approval expiry?"],
  default: ["What does the blueprint say about the kill switch?", "Summarise the C0–C8 action classes", "What's running and what needs me?"],
};

export default function CommandCenter() {
  const { scope, companies } = useScope();
  const company = companies.find((c) => c.id === scope.companyId);
  const projects = useApi<any[]>(scope.companyId ? `/v1/projects${qs({ company_id: scope.companyId })}` : null);
  const recent = useApi<any>(scope.companyId ? `/v1/tasks${qs({ company_id: scope.companyId, limit: 25 })}` : null, 5000);
  const [goal, setGoal] = useState("");
  const [projectId, setProjectId] = useState("");
  const [budget, setBudget] = useState("2.00");
  const [autonomy, setAutonomy] = useState("C2");
  const [preview, setPreview] = useState(false);
  const [files, setFiles] = useState<File[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<Error>();
  const [panelOpen, setPanelOpen] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  useEffect(() => { setSelected(null); setProjectId(""); }, [scope.companyId]);
  const starters = STARTERS[company?.industry_pack] || STARTERS.default;

  const send = async () => {
    if (!goal.trim() || !scope.companyId) return;
    setBusy(true); setErr(undefined);
    try {
      const attachments: string[] = [];
      for (const f of files) {
        const fd = new FormData();
        fd.set("file", f); fd.set("collection", projectId ? `project.${projectId}` : `company.${scope.companyId}`);
        fd.set("company_id", scope.companyId); if (projectId) fd.set("project_id", projectId); fd.set("licence", "internal");
        const r = await api<any>("/v1/documents", { method: "POST", body: fd });
        attachments.push(r.document_id);
      }
      const r = await api<any>("/v1/tasks", { idempotent: true, json: { goal, company_id: scope.companyId, project_id: projectId || null, attachments,
        budget_usd: Number(budget), autonomy_max: autonomy, require_plan_approval: preview } });
      setSelected(r.task_id); setGoal(""); setFiles([]); recent.reload();
    } catch (e) { setErr(e as Error); } finally { setBusy(false); }
  };

  return (
    <div>
      <PageHeader title="Command Center" sub={<>Give an instruction and watch it plan, execute under policy, verify and deliver — scoped to <b className="font-semibold text-ink">{company?.name || "…"}</b>.</>} />
      <div className="grid gap-5 lg:grid-cols-[17rem_minmax(0,1fr)]">
        <aside aria-label="Recent threads" className="order-2 lg:order-1">
          <Card title="Recent tasks" actions={<Button variant="ghost" onClick={() => setSelected(null)}><Icon name="plus" size={14} />New</Button>}>
            {recent.loading && !recent.data ? <Skeleton rows={5} /> : (recent.data?.items || []).length === 0 ? <p className="text-sm text-mute">No tasks yet in this company.</p> : (
              <ul className="-mx-2 max-h-[64vh] space-y-0.5 overflow-y-auto">
                {recent.data.items.map((t: any) => (
                  <li key={t.id}>
                    <button onClick={() => { setSelected(t.id); setPanelOpen(true); }}
                      className={cx("relative w-full rounded-lg px-2.5 py-2 text-left text-[13px] transition-colors hover:bg-bg-2", selected === t.id && "bg-accent/10 hover:bg-accent/10")}>
                      {selected === t.id && <span aria-hidden className="brand-gradient absolute left-0 top-2 bottom-2 w-[3px] rounded-full" />}
                      <span className="line-clamp-2 leading-snug">{t.goal}</span>
                      <span className="mt-1 flex items-center gap-1.5 text-[11px] text-mute"><Status value={t.status} /> {ago(t.created_at)}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </aside>
        <div className="order-1 space-y-5 lg:order-2">
          <div className="relative rounded-2xl p-[1px] [background:linear-gradient(135deg,rgb(var(--accent)/.55),rgb(var(--line))_40%,rgb(var(--line))_60%,rgb(var(--accent-2)/.5))]">
            <div className="animate-in rounded-[15px] bg-panel p-4 shadow-soft sm:p-5">
              <form onSubmit={(e) => { e.preventDefault(); send(); }} aria-label="New instruction">
                <label htmlFor="goal" className="sr-only">Instruction</label>
                <div className="flex gap-3">
                  <span aria-hidden className="brand-gradient mt-1 hidden h-8 w-8 shrink-0 place-items-center rounded-xl text-white shadow-glow sm:grid"><Icon name="spark" size={16} /></span>
                  <textarea id="goal" rows={3} value={goal} onChange={(e) => setGoal(e.target.value)} placeholder="Ask, research, analyse, draft or act — e.g. “Cut dispatch delays in Pune”"
                    onKeyDown={(e) => { if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) send(); }}
                    className="min-h-[84px] w-full resize-y bg-transparent text-[15.5px] leading-relaxed text-ink outline-none placeholder:text-mute/70" />
                </div>
                <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3 text-[13px]">
                  <select aria-label="Project" value={projectId} onChange={(e) => setProjectId(e.target.value)} className={controlCls}>
                    <option value="">No project</option>
                    {(projects.data || []).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                  <label className="flex items-center gap-1.5 text-mute">Budget $<input aria-label="Task budget USD" type="number" min={0} step={0.5} value={budget} onChange={(e) => setBudget(e.target.value)} className={cx(controlCls, "w-20")} /></label>
                  <label className="flex items-center gap-1.5 text-mute" title="Highest action class this task may run without asking (C3+ always need approval)">Autonomy ≤
                    <select aria-label="Autonomy ceiling" value={autonomy} onChange={(e) => setAutonomy(e.target.value)} className={controlCls}>
                      {["C0", "C1", "C2", "C3", "C4"].map((c) => <option key={c}>{c}</option>)}
                    </select></label>
                  <label className="flex cursor-pointer items-center gap-1.5 text-mute"><input type="checkbox" className="h-3.5 w-3.5 accent-[rgb(var(--accent))]" checked={preview} onChange={(e) => setPreview(e.target.checked)} /> Preview &amp; approve plan first</label>
                  <input ref={fileRef} type="file" multiple hidden accept=".pdf,.docx,.xlsx,.csv,.txt,.md,.html,.json" onChange={(e) => setFiles(Array.from(e.target.files || []))} />
                  <Button variant="ghost" onClick={() => fileRef.current?.click()}><Icon name="paperclip" size={14} />Attach{files.length ? ` (${files.length})` : ""}</Button>
                  <Button type="submit" variant="primary" busy={busy} disabled={!goal.trim()} className="ml-auto h-9 px-4">Send <kbd className="rounded bg-white/20 px-1 font-mono text-[10px]">Ctrl ↵</kbd></Button>
                </div>
                {files.length > 0 && <p className="mt-2 text-xs text-mute">Attachments are ingested into this {projectId ? "project" : "company"}&apos;s knowledge scope: {files.map((f) => f.name).join(", ")}</p>}
              </form>
              <ErrorCard error={err} what="Could not start task" />
            </div>
          </div>
          <div className={panelOpen && selected ? "fixed inset-x-0 bottom-0 z-30 max-h-[85vh] overflow-y-auto rounded-t-2xl border-t border-line bg-bg p-3 shadow-pop lg:static lg:max-h-none lg:rounded-none lg:border-0 lg:bg-transparent lg:p-0 lg:shadow-none" : ""}>
            {selected && <div className="mb-2 flex justify-end lg:hidden"><Button variant="ghost" onClick={() => setPanelOpen(false)}>Close</Button></div>}
            {selected ? <TaskView key={selected} taskId={selected} onRetried={setSelected} /> : (
              <section aria-label="Suggested starter tasks" className="animate-in">
                <div className="mb-3 flex items-center justify-between gap-2">
                  <h2 className="text-[13.5px] font-semibold">Suggested starter tasks for {company?.name || "this company"}</h2>
                  {company?.is_sample && <span className="text-xs text-mute"><Badge tone="warn">SAMPLE</Badge> illustrative seed data</span>}
                </div>
                <ul className="grid gap-3 sm:grid-cols-2">
                  {starters.map((s, n) => (
                    <li key={s}>
                      <button onClick={() => setGoal(s)} className="surface hover-lift group flex h-full w-full items-start gap-3 p-4 text-left text-[13.5px] leading-snug">
                        <span aria-hidden className="grid h-8 w-8 shrink-0 place-items-center rounded-lg bg-accent/10 text-accent">
                          <Icon name={(["coin", "pulse", "layers", "send"] as const)[n % 4]} size={15} />
                        </span>
                        <span className="flex-1">{s}</span>
                        <Icon name="arrowRight" size={15} className="mt-0.5 shrink-0 text-mute opacity-0 transition group-hover:translate-x-0.5 group-hover:opacity-100" />
                      </button>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
