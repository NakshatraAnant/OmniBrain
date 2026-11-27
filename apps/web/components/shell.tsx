"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useState } from "react";
import { api, useApi } from "@/lib/api";
import { Badge, cx, ModeBadge } from "./ui";

type Scope = { companyId: string | null; projectId: string | null };
type Ctx = { scope: Scope; setScope: (s: Scope) => void; me: any; system: any; companies: any[]; reloadCompanies: () => void };
const ScopeCtx = createContext<Ctx>({ scope: { companyId: null, projectId: null }, setScope: () => {}, me: null, system: null, companies: [], reloadCompanies: () => {} });
export const useScope = () => useContext(ScopeCtx);

const NAV: { group: string; items: { href: string; label: string; key: string }[] }[] = [
  { group: "Work", items: [
    { href: "/", label: "Command Center", key: "cmd" }, { href: "/dashboard", label: "Main Dashboard", key: "dash" },
    { href: "/tasks", label: "Task Management", key: "tasks" }, { href: "/approvals", label: "Approval Centre", key: "appr" },
  ] },
  { group: "Intelligence", items: [
    { href: "/intelligence", label: "Master Intelligence", key: "mi" }, { href: "/specialists", label: "Specialist Directory", key: "spec" },
    { href: "/activity", label: "Agent Activity", key: "act" }, { href: "/knowledge", label: "Knowledge Library", key: "kn" },
    { href: "/memory", label: "Memory Centre", key: "mem" },
  ] },
  { group: "Execution", items: [
    { href: "/tools", label: "Tool Registry", key: "tools" }, { href: "/integrations", label: "Integrations", key: "int" },
    { href: "/workflows", label: "Workflow Builder", key: "wf" },
  ] },
  { group: "Governance", items: [
    { href: "/evals", label: "Evaluation Dashboard", key: "eval" }, { href: "/audit", label: "Audit Log", key: "audit" },
    { href: "/costs", label: "Cost Dashboard", key: "cost" }, { href: "/settings", label: "Settings", key: "set" },
    { href: "/users", label: "Users & Permissions", key: "users" },
  ] },
];

function useTheme(): [string, () => void] {
  const [t, setT] = useState("light");
  useEffect(() => {
    let v = "light";
    try { v = localStorage.getItem("ob-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"); } catch { /* storage unavailable */ }
    setT(v);
    document.documentElement.classList.toggle("dark", v === "dark");
  }, []);
  return [t, () => {
    const n = t === "dark" ? "light" : "dark";
    setT(n);
    document.documentElement.classList.toggle("dark", n === "dark");
    try { localStorage.setItem("ob-theme", n); } catch { /* ignore */ }
  }];
}

export function AppShell({ children }: { children: ReactNode }) {
  const path = usePathname();
  const router = useRouter();
  const me = useApi<any>("/v1/auth/me");
  const system = useApi<any>("/v1/system", 30000);
  const companies = useApi<any[]>("/v1/companies");
  const approvals = useApi<any[]>("/v1/approvals?status=pending", 15000);
  const [scope, setScopeState] = useState<Scope>({ companyId: null, projectId: null });
  const [open, setOpen] = useState(false);
  const [theme, toggle] = useTheme();
  useEffect(() => {
    try { const s = JSON.parse(localStorage.getItem("ob-scope") || "null"); if (s) setScopeState(s); } catch { /* ignore */ }
  }, []);
  useEffect(() => {
    if (!scope.companyId && companies.data?.length) setScopeState({ companyId: companies.data[0].id, projectId: null });
  }, [companies.data, scope.companyId]);
  useEffect(() => setOpen(false), [path]);
  const setScope = (s: Scope) => { setScopeState(s); try { localStorage.setItem("ob-scope", JSON.stringify(s)); } catch { /* ignore */ } };
  const ctx = useMemo<Ctx>(() => ({ scope, setScope, me: me.data, system: system.data, companies: companies.data || [], reloadCompanies: companies.reload }),
    [scope, me.data, system.data, companies.data, companies.reload]);
  const pending = approvals.data?.length || 0;
  const mode = system.data?.model?.mode;
  return (
    <ScopeCtx.Provider value={ctx}>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-panel focus:px-3 focus:py-2">Skip to content</a>
      {system.data?.kill_switch_global && (
        <div role="alert" className="bg-bad px-4 py-1.5 text-center text-sm font-medium text-white">Kill switch active — all autonomous execution is paused. <Link className="underline" href="/settings">Settings</Link></div>
      )}
      {system.data?.dev_login_enabled && (
        <div className="bg-warn/15 px-4 py-1 text-center text-xs text-warn">Development login is enabled — never run this configuration in production.</div>
      )}
      <div className="flex min-h-screen">
        <nav aria-label="Primary" className={cx("fixed inset-y-0 left-0 z-30 w-60 shrink-0 overflow-y-auto border-r border-line bg-panel transition-transform lg:static lg:translate-x-0",
          open ? "translate-x-0" : "-translate-x-full")}>
          <div className="flex items-center gap-2 border-b border-line px-4 py-3">
            <span className="grid h-7 w-7 place-items-center rounded bg-accent font-mono text-sm font-bold text-white" aria-hidden>Ω</span>
            <div><p className="text-sm font-semibold tracking-wide">OMNIBRAIN</p><p className="text-[10px] text-mute">v2.0 · governed intelligence</p></div>
          </div>
          {NAV.map((g) => (
            <div key={g.group} className="px-2 py-2">
              <p className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-mute">{g.group}</p>
              <ul>
                {g.items.map((i) => {
                  const active = i.href === "/" ? path === "/" : path.startsWith(i.href);
                  return (
                    <li key={i.key}>
                      <Link href={i.href} aria-current={active ? "page" : undefined}
                        className={cx("flex items-center justify-between rounded-md px-2 py-1.5 text-sm", active ? "bg-accent/10 font-medium text-accent" : "text-ink hover:bg-bg")}>
                        <span>{i.label}</span>
                        {i.key === "appr" && pending > 0 && <Badge tone="warn">{pending}</Badge>}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </nav>
        {open && <div className="fixed inset-0 z-20 bg-black/30 lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-10 flex flex-wrap items-center gap-2 border-b border-line bg-panel/95 px-3 py-2 backdrop-blur">
            <button className="rounded-md border border-line px-2 py-1 text-sm lg:hidden" onClick={() => setOpen(true)} aria-label="Open navigation">☰</button>
            <label className="sr-only" htmlFor="scope-company">Company scope</label>
            <select id="scope-company" value={scope.companyId || ""} onChange={(e) => setScope({ companyId: e.target.value || null, projectId: null })}
              className="max-w-[16rem] rounded-md border border-line bg-bg px-2 py-1 text-sm" title="Active company scope — every task, retrieval and memory read is scoped to it">
              {(companies.data || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
            <span className="text-xs text-mute">scope</span>
            <div className="ml-auto flex items-center gap-2">
              {mode && <span title={`Model routing: ${mode}. ${system.data?.model?.providers_configured?.length ? "" : "No provider API key configured."}`}><ModeBadge mode={mode === "live" ? "live" : "mock"} /></span>}
              {system.data?.sandbox?.status !== "ok" && system.data && <Badge tone="bad">sandbox unreachable</Badge>}
              <button onClick={toggle} className="rounded-md border border-line px-2 py-1 text-sm" aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>{theme === "dark" ? "☀" : "☾"}</button>
              <span className="hidden text-xs text-mute sm:inline">{me.data?.email}</span>
              <button className="rounded-md border border-line px-2 py-1 text-xs" onClick={async () => { await api("/v1/auth/logout", { method: "POST" }).catch(() => {}); router.push("/login"); }}>Sign out</button>
            </div>
          </header>
          <main id="main" className="mx-auto w-full max-w-[1400px] flex-1 p-3 sm:p-5">{children}</main>
        </div>
      </div>
    </ScopeCtx.Provider>
  );
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
      <div><h1 className="text-lg font-semibold">{title}</h1>{sub && <p className="text-sm text-mute">{sub}</p>}</div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
