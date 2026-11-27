"use client";
import { useState } from "react";
import { PageHeader } from "@/components/shell";
import { ActionClass, Badge, Button, Drawer, ErrorCard, inputCls, Loadable, Status, Table, Td } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { ago } from "@/lib/format";

export default function Tools() {
  const t = useApi<any[]>("/v1/tools", 15000);
  const [sel, setSel] = useState<any>(null);
  const [q, setQ] = useState("");
  const [err, setErr] = useState<Error>();
  return (
    <div>
      <PageHeader title="Tool Registry" sub="Every tool's typed contract, action class, grants and health. All calls pass through the policy engine." />
      <input aria-label="Filter tools" className={`${inputCls} mb-3 max-w-sm`} placeholder="Filter by name or category…" value={q} onChange={(e) => setQ(e.target.value)} />
      <ErrorCard error={err} />
      <Loadable state={t} what="Tools" rows={10}>
        {(list) => (
          <Table head={["Tool", "Class", "Category", "Health", "Calls (7d)", "Idempotency", "Untrusted output", ""]} caption="Tool registry">
            {list.filter((x) => !q || `${x.name} ${x.category}`.includes(q.toLowerCase())).map((x) => (
              <tr key={x.name}>
                <Td><button className="font-mono text-sm hover:underline" onClick={() => setSel(x)}>{x.name}</button> <span className="text-[11px] text-mute">v{x.version}</span>
                  {x.test_only && <Badge tone="warn">test only</Badge>}<p className="line-clamp-1 text-xs text-mute">{x.description}</p></Td>
                <Td><ActionClass value={x.action_class} /></Td>
                <Td className="text-xs">{x.category}{x.connector ? ` · ${x.connector}` : ""}</Td>
                <Td><Status value={x.health} />{x.disabled_reason && <p className="text-[11px] text-mute">{x.disabled_reason}</p>}</Td>
                <Td className="text-xs">{x.calls_7d} {x.errors_7d ? <span className="text-bad">({x.errors_7d} err)</span> : ""}<p className="text-[11px] text-mute">{x.last_used ? ago(x.last_used) : "never"}</p></Td>
                <Td className="text-xs">{x.idempotency}</Td>
                <Td>{x.untrusted_output ? <Badge tone="warn">untrusted</Badge> : "—"}</Td>
                <Td>{x.implemented && <Button variant="ghost" onClick={async () => { setErr(undefined); try { await api(`/v1/tools/${x.name}`, { method: "PATCH", json: { enabled: !x.enabled, note: x.enabled ? "disabled by owner" : null } }); t.reload(); } catch (e) { setErr(e as Error); } }}>{x.enabled ? "Disable" : "Enable"}</Button>}</Td>
              </tr>
            ))}
          </Table>
        )}
      </Loadable>
      <Drawer open={!!sel} onClose={() => setSel(null)} title={sel ? `${sel.name} v${sel.version}` : ""}>
        {sel && (
          <div className="space-y-3 text-sm">
            <p>{sel.description}</p>
            <dl className="grid grid-cols-[10rem_1fr] gap-1 text-xs">
              {[["Action class", sel.action_class], ["Rate limit", sel.rate_limit], ["Timeout", `${sel.timeout_s}s`], ["Idempotency", sel.idempotency], ["Compensation", sel.compensation || "—"],
                ["Reversibility", sel.reversibility], ["Untrusted output", sel.untrusted_output ? "yes — wrapped as data" : "no"], ["Audit", sel.audit], ["Default grants", sel.permissions?.join(", ") || "—"],
                ["Permitted by matrix", sel.granted_to?.join(", ")]].map(([k, v]) => <><dt key={`${k}k`} className="text-mute">{k}</dt><dd key={`${k}v`}>{v}</dd></>)}
            </dl>
            <div><p className="font-medium">Input schema</p><pre className="mt-1 overflow-x-auto rounded bg-bg p-2 text-[11px]">{JSON.stringify(sel.input_schema, null, 2)}</pre></div>
            <div><p className="font-medium">Output schema</p><pre className="mt-1 overflow-x-auto rounded bg-bg p-2 text-[11px]">{JSON.stringify(sel.output_schema, null, 2)}</pre></div>
          </div>
        )}
      </Drawer>
    </div>
  );
}
