"use client";
import { useState } from "react";
import { LineChart } from "@/components/charts";
import { PageHeader } from "@/components/shell";
import { Badge, Button, Card, Drawer, ErrorCard, Loadable, Skeleton, Status, Table, Td } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { dt, pct } from "@/lib/format";

export default function Evals() {
  const suites = useApi<any[]>("/v1/evals/suites", 5000);
  const [sel, setSel] = useState<string | null>(null);
  const [run, setRun] = useState<string | null>(null);
  const [err, setErr] = useState<Error>();
  return (
    <div>
      <PageHeader title="Evaluation Dashboard" sub="Suites → pass rates → regressions → cost/latency. Results are stored against model route, config hash and benchmark version. Blocked cases never count as passes." />
      <ErrorCard error={err} what="Could not start suite" />
      <Loadable state={suites} what="Suites" rows={8}>
        {(list) => (
          <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
            {list.map((s) => {
              const r = s.last_run;
              return (
                <div key={s.id} className="rounded-lg border border-line bg-panel p-3">
                  <div className="flex items-start justify-between gap-2"><div><p className="font-mono text-xs text-mute">{s.id}</p><p className="text-sm font-medium">{s.title}</p></div>
                    {r ? <Status value={s.running ? "running" : r.suite_passed ? "passed" : r.status === "error" ? "error" : "failed"} /> : <Badge>unexecuted</Badge>}</div>
                  <p className="mt-1 text-xs text-mute">{s.cases} cases · {s.kind}{s.specialist ? ` · ${s.specialist}` : ""} · threshold {JSON.stringify(s.threshold)}</p>
                  {r && <p className="mt-1 text-xs">{r.passed}/{r.total - r.blocked} passed{r.blocked ? ` · ${r.blocked} blocked` : ""} · pass {pct(r.metrics?.pass_rate)} · {r.model_mode} · {dt(r.ended_at || r.started_at)}</p>}
                  {r?.metrics && Object.keys(r.metrics).filter((k) => !["pass_rate", "p50_latency_ms", "p95_latency_ms", "cost_usd", "critical_failures", "caveat", "passed_threshold"].includes(k)).length > 0 && (
                    <p className="mt-1 text-[11px] text-mute">{Object.entries(r.metrics).filter(([k]) => !["pass_rate", "p50_latency_ms", "p95_latency_ms", "cost_usd", "caveat", "passed_threshold"].includes(k)).map(([k, v]) => `${k}=${typeof v === "number" ? Math.round(v * 1000) / 1000 : v}`).join(" · ")}</p>)}
                  {r && <p className="text-[11px] text-mute">p50 {r.metrics?.p50_latency_ms} ms · p95 {r.metrics?.p95_latency_ms} ms · ${Number(r.cost_usd || 0).toFixed(4)}</p>}
                  <div className="mt-2 flex gap-2">
                    <Button variant="primary" busy={s.running} onClick={async () => { setErr(undefined); try { await api("/v1/evals/run", { json: { suite: s.id } }); suites.reload(); } catch (e) { setErr(e as Error); } }}>Run suite</Button>
                    <Button onClick={() => setSel(s.id)}>History &amp; compare</Button>
                    {r && <Button variant="ghost" onClick={() => setRun(r.id)}>Failures</Button>}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Loadable>
      <Drawer open={!!sel} onClose={() => setSel(null)} title={`Suite ${sel}`}>{sel && <SuiteHistory suite={sel} onOpen={setRun} />}</Drawer>
      <Drawer open={!!run} onClose={() => setRun(null)} title="Run results — failure explorer">{run && <RunDetail id={run} />}</Drawer>
    </div>
  );
}

function SuiteHistory({ suite, onOpen }: { suite: string; onOpen: (id: string) => void }) {
  const h = useApi<any[]>(`/v1/evals/results${qs({ suite })}`);
  const c = useApi<any[]>(`/v1/evals/compare${qs({ suite })}`);
  if (!h.data) return <Skeleton rows={6} />;
  return (
    <div className="space-y-4">
      <LineChart label="Pass rate over time" points={[...h.data].reverse().map((r) => ({ x: dt(r.started_at), y: r.total - r.blocked ? r.passed / (r.total - r.blocked) : 0 }))} />
      <Card title="Model / configuration comparison">
        <Table head={["Route", "Config", "Runs", "Avg pass", "Avg ms", "Avg $"]}>{(c.data || []).map((r, i) => <tr key={i}><Td className="text-xs">{r.model_route}</Td><Td className="font-mono text-xs">{r.config_hash || "—"}</Td><Td>{r.runs}</Td><Td>{pct(r.pass_rate)}</Td><Td>{Math.round(r.avg_ms)}</Td><Td>{Number(r.avg_cost).toFixed(4)}</Td></tr>)}</Table>
      </Card>
      <Table head={["Started", "Passed", "Failed", "Blocked", "Suite", ""]}>{h.data.map((r) => <tr key={r.id}><Td className="text-xs">{dt(r.started_at)}</Td><Td>{r.passed}</Td><Td>{r.failed}</Td><Td>{r.blocked}</Td><Td><Status value={r.suite_passed ? "passed" : r.status === "running" ? "running" : "failed"} /></Td><Td><Button variant="ghost" onClick={() => onOpen(r.id)}>Open</Button></Td></tr>)}</Table>
    </div>
  );
}

function RunDetail({ id }: { id: string }) {
  const [filter, setFilter] = useState<string>("");
  const r = useApi<any>(`/v1/evals/runs/${id}${qs({ status: filter })}`);
  if (!r.data) return <Skeleton rows={8} />;
  return (
    <div className="space-y-3 text-sm">
      <p>{r.data.suite} · {r.data.model_route} · benchmark {r.data.benchmark_version} · git {r.data.git_sha || "—"} · {r.data.passed}/{r.data.total} passed, {r.data.blocked} blocked</p>
      {r.data.error && <p className="text-bad">Runner error: {r.data.error}</p>}
      <div className="flex gap-1">{["", "failed", "blocked", "error", "passed"].map((s) => <Button key={s} variant={filter === s ? "primary" : "default"} onClick={() => setFilter(s)}>{s || "all"}</Button>)}</div>
      <ul className="space-y-2">{r.data.results.map((x: any) => (
        <li key={x.case_id} className="rounded-xl border border-line bg-panel-2 p-3">
          <p className="flex flex-wrap items-center gap-2"><span className="font-mono text-xs">{x.case_id}</span><Status value={x.status} />{x.critical_failure && <Badge tone="bad">critical</Badge>}<span className="text-xs text-mute">{x.latency_ms} ms</span></p>
          <p className="mt-1 text-xs">{x.reason}</p>
          <details><summary className="cursor-pointer text-xs text-mute">evidence</summary><pre className="mt-1 max-h-64 overflow-auto rounded bg-bg p-2 text-[11px]">{JSON.stringify(x.evidence, null, 1)}</pre></details>
        </li>))}</ul>
    </div>
  );
}
