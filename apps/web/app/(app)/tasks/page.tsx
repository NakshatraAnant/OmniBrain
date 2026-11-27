"use client";
import { useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { TaskView } from "@/components/task-view";
import { Button, Drawer, Empty, ErrorCard, inputCls, Skeleton, Status, Table, Td } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { ago, usd } from "@/lib/format";

const FILTERS = [["", "All"], ["queued", "Queued"], ["running", "Running"], ["waiting", "Waiting"], ["done", "Done"], ["failed", "Failed"], ["cancelled", "Cancelled"]];

export default function Tasks() {
  const { scope } = useScope();
  const [status, setStatus] = useState("");
  const [allCompanies, setAll] = useState(true);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(0);
  const [open, setOpen] = useState<string | null>(null);
  const t = useApi<any>(`/v1/tasks${qs({ status, company_id: allCompanies ? null : scope.companyId, q, limit: 25, offset: page * 25 })}`, 6000);
  return (
    <div>
      <PageHeader title="Task Management" sub="All tasks with status; open one for detail, trace, cancel or retry." />
      <div className="mb-3 flex flex-wrap items-center gap-2" role="group" aria-label="Status filters">
        {FILTERS.map(([v, l]) => <Button key={v} variant={status === v ? "primary" : "default"} onClick={() => { setStatus(v); setPage(0); }}>{l}{v && t.data?.counts?.[v] !== undefined ? ` (${t.data.counts[v]})` : ""}</Button>)}
        <label className="ml-2 flex items-center gap-1 text-sm"><input type="checkbox" checked={!allCompanies} onChange={(e) => setAll(!e.target.checked)} /> current company only</label>
        <input aria-label="Search tasks" placeholder="Search…" className={`${inputCls} ml-auto max-w-xs`} value={q} onChange={(e) => { setQ(e.target.value); setPage(0); }} />
      </div>
      {t.error && <ErrorCard error={t.error} retry={t.reload} />}
      {!t.data ? <Skeleton rows={8} /> : t.data.items.length === 0 ? <Empty title="No tasks" /> : (
        <>
          <div className="hidden md:block">
            <Table head={["Status", "Goal", "Company", "Specialists", "Cost", "Created", ""]} caption="Tasks">
              {t.data.items.map((x: any) => (
                <tr key={x.id} className="hover:bg-bg">
                  <Td><Status value={x.status} />{x.status_reason && <p className="mt-0.5 text-[11px] text-mute">{x.status_reason}</p>}</Td>
                  <Td className="max-w-md"><button className="text-left hover:underline" onClick={() => setOpen(x.id)}>{x.goal}</button></Td>
                  <Td className="text-xs">{x.company_name}</Td>
                  <Td className="text-xs">{(x.specialist_ids || []).join(", ")}</Td>
                  <Td className="tabular-nums text-xs">{usd(x.cost_usd)}</Td>
                  <Td className="text-xs text-mute">{ago(x.created_at)}</Td>
                  <Td><Button variant="ghost" onClick={() => setOpen(x.id)}>Details</Button></Td>
                </tr>
              ))}
            </Table>
          </div>
          <ul className="space-y-2 md:hidden">{t.data.items.map((x: any) => (
            <li key={x.id}><button onClick={() => setOpen(x.id)} className="w-full rounded-lg border border-line bg-panel p-3 text-left text-sm"><Status value={x.status} /><p className="mt-1">{x.goal}</p><p className="text-xs text-mute">{x.company_name} · {ago(x.created_at)}</p></button></li>))}</ul>
          <div className="mt-3 flex items-center justify-between text-sm text-mute">
            <span>{t.data.total} tasks</span>
            <div className="flex gap-2"><Button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</Button><Button disabled={(page + 1) * 25 >= t.data.total} onClick={() => setPage(page + 1)}>Next</Button></div>
          </div>
        </>
      )}
      <Drawer open={!!open} onClose={() => setOpen(null)} title="Task detail">{open && <TaskView taskId={open} onRetried={setOpen} />}</Drawer>
    </div>
  );
}
