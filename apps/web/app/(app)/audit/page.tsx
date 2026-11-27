"use client";
import { useState } from "react";
import { PageHeader } from "@/components/shell";
import { Badge, Button, Drawer, inputCls, Loadable, Table, Td } from "@/components/ui";
import { qs, useApi } from "@/lib/api";
import { dt } from "@/lib/format";

export default function Audit() {
  const [f, setF] = useState({ action: "", actor: "", target: "" });
  const [before, setBefore] = useState<number | null>(null);
  const a = useApi<any>(`/v1/audit${qs({ ...f, before_seq: before, limit: 100 })}`);
  const v = useApi<any>("/v1/audit/verify", 60000);
  const [sel, setSel] = useState<any>(null);
  return (
    <div>
      <PageHeader title="Audit Log" sub="Append-only, per-tenant SHA-256 hash chain. The database rejects updates and deletes; verification recomputes every link." actions={<>
        <Button onClick={v.reload}>Verify chain</Button>
        <a className="rounded-md border border-line px-3 py-1.5 text-sm" href="/api/v1/audit/export">Export (NDJSON)</a></>} />
      {v.data && (v.data.ok ? (
        <p className="mb-3 rounded border border-good/40 bg-good/5 px-3 py-2 text-sm text-good" role="status">✔ Integrity verified: {v.data.checked} events, head {v.data.head?.slice(0, 16)}… ({dt(v.data.verified_at)})</p>
      ) : (
        <div role="alert" className="mb-3 rounded border-2 border-bad bg-bad/10 px-3 py-2 text-sm text-bad">
          <p className="font-semibold">INTEGRITY FAILURE — the audit chain does not verify ({v.data.failures.length} problems in {v.data.checked} events).</p>
          <ul className="mt-1 list-disc pl-5 text-xs">{v.data.failures.slice(0, 8).map((x: any, i: number) => <li key={i}>seq {x.seq}: {x.problem}</li>)}</ul>
        </div>
      ))}
      <div className="mb-3 grid gap-2 sm:grid-cols-4">
        <input aria-label="Action prefix" className={inputCls} placeholder="action (e.g. approval.)" value={f.action} onChange={(e) => { setF({ ...f, action: e.target.value }); setBefore(null); }} />
        <input aria-label="Actor" className={inputCls} placeholder="actor" value={f.actor} onChange={(e) => { setF({ ...f, actor: e.target.value }); setBefore(null); }} />
        <input aria-label="Target" className={inputCls} placeholder="target" value={f.target} onChange={(e) => { setF({ ...f, target: e.target.value }); setBefore(null); }} />
      </div>
      <Loadable state={a} what="Audit events" rows={10}>
        {(x) => (
          <>
            <Table head={["#", "When", "Actor", "Action", "Target", "Hash"]} caption="Audit events">
              {x.items.map((e: any) => (
                <tr key={e.id} className="cursor-pointer hover:bg-bg" onClick={() => setSel(e)}>
                  <Td className="font-mono text-xs">{e.seq}</Td><Td className="text-xs">{dt(e.created_at)}</Td><Td className="text-xs">{e.actor}</Td>
                  <Td><Badge>{e.action}</Badge></Td><Td className="max-w-[14rem] truncate text-xs">{e.target}</Td><Td className="font-mono text-[11px] text-mute">{e.hash.slice(0, 12)}</Td>
                </tr>
              ))}
            </Table>
            <div className="mt-3 flex gap-2">
              <Button disabled={!before} onClick={() => setBefore(null)}>Newest</Button>
              <Button disabled={x.items.length < 100} onClick={() => setBefore(x.items.at(-1)?.seq)}>Older</Button>
            </div>
          </>
        )}
      </Loadable>
      <Drawer open={!!sel} onClose={() => setSel(null)} title={sel ? `Event #${sel.seq}` : ""}>
        {sel && (
          <div className="space-y-2 text-sm">
            <p><Badge>{sel.action}</Badge> by {sel.actor} on {sel.target || "—"} · {dt(sel.created_at)}</p>
            <dl className="grid grid-cols-[7rem_1fr] gap-1 break-all font-mono text-[11px]"><dt className="text-mute">prev_hash</dt><dd>{sel.prev_hash || "GENESIS"}</dd><dt className="text-mute">details_hash</dt><dd>{sel.details_hash}</dd><dt className="text-mute">hash</dt><dd>{sel.hash}</dd></dl>
            <pre className="overflow-x-auto rounded bg-bg p-2 text-[11px]">{JSON.stringify(sel.details, null, 2)}</pre>
          </div>
        )}
      </Drawer>
    </div>
  );
}
