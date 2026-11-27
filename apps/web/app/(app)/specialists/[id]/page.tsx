"use client";
import { use, useState } from "react";
import { LineChart } from "@/components/charts";
import { PageHeader } from "@/components/shell";
import { ActionClass, Badge, Button, Card, ErrorCard, Loadable, Status, Table, Td, Tabs } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { dt } from "@/lib/format";
import { LevelBadge } from "@/components/level-badge";

export default function Specialist({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const s = useApi<any>(`/v1/specialists/${id}`, 10000);
  const [tab, setTab] = useState("overview");
  const [msg, setMsg] = useState<string>();
  const [err, setErr] = useState<Error>();
  return (
    <Loadable state={s} what="Specialist" rows={8}>
      {(x) => (
        <div className="space-y-4">
          <PageHeader title={x.name} sub={<>{x.id}.{x.version} · config {x.config_hash} · prompt {x.prompt_hash}</>} actions={
            <Button variant="primary" onClick={async () => {
              setErr(undefined); setMsg(undefined);
              try { for (const suite of x.evaluation_suites) await api("/v1/evals/run", { json: { suite } }); setMsg(`Started ${x.evaluation_suites.join(", ")} — results appear below and in the Evaluation Dashboard.`); } catch (e) { setErr(e as Error); }
            }}>Run evaluation suites</Button>} />
          <div className="flex flex-wrap items-center gap-2"><LevelBadge level={x.level} /><span className="text-sm text-mute">{x.level?.reason}</span></div>
          {msg && <p className="text-sm text-good" role="status">{msg}</p>}
          <ErrorCard error={err} />
          <Tabs value={tab} onChange={setTab} tabs={[{ id: "overview", label: "Overview" }, { id: "tools", label: "Tools & limits" }, { id: "evidence", label: "Evidence" }, { id: "config", label: "Config (27 fields)" }]} />
          {tab === "overview" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Mission"><p className="text-sm">{x.mission}</p><p className="mt-2 text-sm text-mute">{x.business_purpose}</p></Card>
              <Card title="Competencies"><div className="flex flex-wrap gap-1">{x.competencies?.map((c: string) => <Badge key={c}>{c}</Badge>)}</div><p className="mt-2 text-xs text-mute">Dependencies: {x.dependencies}</p></Card>
            </div>
          )}
          {tab === "tools" && (
            <div className="grid gap-4 lg:grid-cols-2">
              <Card title="Tool grants"><ul className="space-y-1 font-mono text-sm">{x.tools.map((t: string) => <li key={t}>{t}</li>)}</ul>{x.forbidden_tools?.length > 0 && <p className="mt-2 text-xs text-bad">Forbidden: {x.forbidden_tools.join(", ")}</p>}</Card>
              <Card title="Action-class limits (Table 204)"><ul className="grid grid-cols-3 gap-1 text-sm">{Object.entries(x.action_limits).map(([ac, v]: any) => (
                <li key={ac} className="flex items-center gap-1"><ActionClass value={ac} /><Badge tone={v === "Y" ? "good" : v === "A" ? "warn" : v === "D" ? "accent" : "bad"}>{{ Y: "autonomous", A: "approval", D: "draft only", N: "forbidden" }[v as string]}</Badge></li>))}</ul></Card>
            </div>
          )}
          {tab === "evidence" && (
            <div className="space-y-4">
              <Card title="Suites on current config">
                <Table head={["Suite", "Latest", "Blocked", "Route", "When"]}>{Object.entries(x.level?.suites || {}).map(([sid, r]: any) => (
                  <tr key={sid}><Td className="font-mono">{sid}</Td><Td>{r ? <Status value={r.passed ? "passed" : r.failed ? "failed" : "unverified"} /> : <Badge>never run</Badge>}</Td><Td>{r?.blocked ?? "—"}</Td><Td className="text-xs">{r?.model_route}</Td><Td className="text-xs">{dt(r?.at)}</Td></tr>))}</Table>
              </Card>
              <Card title="Evaluation history">
                <LineChart label="Pass rate over runs" points={[...x.eval_history].reverse().map((r: any) => ({ x: `${r.suite} ${dt(r.started_at)}`, y: r.total - r.blocked ? r.passed / (r.total - r.blocked) : 0 }))} />
                <Table head={["Suite", "Passed", "Failed", "Blocked", "Mode", "Config", "Started"]}>{x.eval_history.map((r: any) => (
                  <tr key={r.id}><Td className="font-mono">{r.suite}</Td><Td>{r.passed}/{r.total}</Td><Td>{r.failed}</Td><Td>{r.blocked}</Td><Td>{r.model_mode}</Td><Td className="font-mono text-xs">{r.config_hash}</Td><Td className="text-xs">{dt(r.started_at)}</Td></tr>))}</Table>
              </Card>
            </div>
          )}
          {tab === "config" && (
            <Card title="Blueprint specification (Volume XIII, verbatim)">
              <dl className="grid gap-x-4 gap-y-2 text-sm sm:grid-cols-[14rem_1fr]">{Object.entries(x.config.blueprint_fields).map(([k, v]: any) => <><dt key={`${k}-k`} className="text-mute">{k.replace(/_/g, " ")}</dt><dd key={`${k}-v`}>{v}</dd></>)}</dl>
              <details className="mt-3"><summary className="cursor-pointer text-sm font-medium">Operating instructions (prompt)</summary><pre className="mt-2 whitespace-pre-wrap text-xs">{x.prompt}</pre></details>
              <p className="mt-2 text-xs text-mute">Version history: {x.config.version_history.map((h: any) => `${h.version} (${h.date}): ${h.change}`).join("; ")}</p>
            </Card>
          )}
        </div>
      )}
    </Loadable>
  );
}
