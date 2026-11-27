"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { createContext, type ReactNode, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api, useApi } from "@/lib/api";
import { BrandMark, Icon, type IconName } from "./icons";
import { Badge, cx, ModeBadge } from "./ui";

type Scope = { companyId: string | null; projectId: string | null };
type Ctx = { scope: Scope; setScope: (s: Scope) => void; me: any; system: any; companies: any[]; reloadCompanies: () => void };
const ScopeCtx = createContext<Ctx>({ scope: { companyId: null, projectId: null }, setScope: () => {}, me: null, system: null, companies: [], reloadCompanies: () => {} });
export const useScope = () => useContext(ScopeCtx);

type NavItem = { href: string; label: string; key: string; icon: IconName };
const NAV: { group: string; items: NavItem[] }[] = [
  { group: "Work", items: [
    { href: "/", label: "Command Center", key: "cmd", icon: "spark" }, { href: "/dashboard", label: "Main Dashboard", key: "dash", icon: "grid" },
    { href: "/tasks", label: "Task Management", key: "tasks", icon: "list" }, { href: "/approvals", label: "Approval Centre", key: "appr", icon: "shield" },
  ] },
  { group: "Intelligence", items: [
    { href: "/intelligence", label: "Master Intelligence", key: "mi", icon: "brain" }, { href: "/specialists", label: "Specialist Directory", key: "spec", icon: "users" },
    { href: "/activity", label: "Agent Activity", key: "act", icon: "pulse" }, { href: "/knowledge", label: "Knowledge Library", key: "kn", icon: "book" },
    { href: "/memory", label: "Memory Centre", key: "mem", icon: "memory" },
  ] },
  { group: "Execution", items: [
    { href: "/tools", label: "Tool Registry", key: "tools", icon: "wrench" }, { href: "/integrations", label: "Integrations", key: "int", icon: "plug" },
    { href: "/workflows", label: "Workflow Builder", key: "wf", icon: "flow" },
  ] },
  { group: "Governance", items: [
    { href: "/evals", label: "Evaluation Dashboard", key: "eval", icon: "gauge" }, { href: "/audit", label: "Audit Log", key: "audit", icon: "scroll" },
    { href: "/costs", label: "Cost Dashboard", key: "cost", icon: "coin" }, { href: "/settings", label: "Settings", key: "set", icon: "gear" },
    { href: "/users", label: "Users & Permissions", key: "users", icon: "key" },
  ] },
];
const ALL = NAV.flatMap((g) => g.items.map((i) => ({ ...i, group: g.group })));
const isActive = (href: string, path: string) => (href === "/" ? path === "/" : path.startsWith(href));

function useTheme(): [string, () => void] {
  const [t, setT] = useState("light");
  useEffect(() => { setT(document.documentElement.classList.contains("dark") ? "dark" : "light"); }, []);
  return [t, () => {
    const n = t === "dark" ? "light" : "dark";
    setT(n);
    document.documentElement.classList.toggle("dark", n === "dark");
    try { localStorage.setItem("ob-theme", n); } catch { /* storage unavailable */ }
  }];
}

/** Ctrl/⌘+K quick switcher across the 19 screens. */
function CommandPalette({ open, onClose }: { open: boolean; onClose: () => void }) {
  const router = useRouter();
  const [q, setQ] = useState("");
  const [i, setI] = useState(0);
  const ref = useRef<HTMLInputElement>(null);
  const hits = useMemo(() => ALL.filter((x) => `${x.label} ${x.group}`.toLowerCase().includes(q.trim().toLowerCase())), [q]);
  useEffect(() => { if (open) { setQ(""); setI(0); setTimeout(() => ref.current?.focus(), 0); } }, [open]);
  useEffect(() => setI(0), [q]);
  if (!open) return null;
  const go = (href: string) => { onClose(); router.push(href); };
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center bg-[rgb(8_10_20/.45)] p-4 pt-[12vh] backdrop-blur-[2px]" onClick={onClose}>
      <div role="dialog" aria-modal="true" aria-label="Go to screen" onClick={(e) => e.stopPropagation()}
        className="animate-in w-full max-w-lg overflow-hidden rounded-2xl border border-line bg-panel shadow-pop">
        <div className="flex items-center gap-2 border-b border-line px-4">
          <Icon name="search" className="text-mute" />
          <input ref={ref} value={q} onChange={(e) => setQ(e.target.value)} placeholder="Jump to a screen…" aria-label="Search screens"
            onKeyDown={(e) => {
              if (e.key === "Escape") onClose();
              if (e.key === "ArrowDown") { e.preventDefault(); setI((v) => Math.min(hits.length - 1, v + 1)); }
              if (e.key === "ArrowUp") { e.preventDefault(); setI((v) => Math.max(0, v - 1)); }
              if (e.key === "Enter" && hits[i]) go(hits[i].href);
            }}
            className="h-12 flex-1 bg-transparent text-[15px] outline-none placeholder:text-mute/70" />
          <kbd className="rounded-md border border-line px-1.5 py-0.5 font-mono text-[10px] text-mute">Esc</kbd>
        </div>
        <ul className="max-h-[50vh] overflow-y-auto p-2" role="listbox" aria-label="Screens">
          {hits.length === 0 && <li className="px-3 py-6 text-center text-sm text-mute">No screen matches “{q}”.</li>}
          {hits.map((h, n) => (
            <li key={h.key} role="option" aria-selected={n === i}>
              <button onMouseEnter={() => setI(n)} onClick={() => go(h.href)}
                className={cx("flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm", n === i ? "bg-accent/10 text-ink" : "text-ink/90")}>
                <span className={cx("grid h-7 w-7 place-items-center rounded-lg border", n === i ? "border-accent/30 bg-accent/10 text-accent" : "border-line text-mute")}><Icon name={h.icon} /></span>
                <span className="flex-1">{h.label}</span>
                <span className="text-[11px] text-mute">{h.group}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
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
  const [palette, setPalette] = useState(false);
  const [theme, toggle] = useTheme();
  useEffect(() => {
    try { const s = JSON.parse(localStorage.getItem("ob-scope") || "null"); if (s) setScopeState(s); } catch { /* ignore */ }
  }, []);
  useEffect(() => {
    if (!scope.companyId && companies.data?.length) setScopeState({ companyId: companies.data[0].id, projectId: null });
  }, [companies.data, scope.companyId]);
  useEffect(() => setOpen(false), [path]);
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((v) => !v); } };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  const setScope = (s: Scope) => { setScopeState(s); try { localStorage.setItem("ob-scope", JSON.stringify(s)); } catch { /* ignore */ } };
  const ctx = useMemo<Ctx>(() => ({ scope, setScope, me: me.data, system: system.data, companies: companies.data || [], reloadCompanies: companies.reload }),
    [scope, me.data, system.data, companies.data, companies.reload]);
  const pending = approvals.data?.length || 0;
  const mode = system.data?.model?.mode;
  const current = ALL.find((x) => isActive(x.href, path));
  const email: string = me.data?.email || "";
  return (
    <ScopeCtx.Provider value={ctx}>
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded-lg focus:bg-panel focus:px-3 focus:py-2 focus:shadow-pop">Skip to content</a>
      {system.data?.kill_switch_global && (
        <div role="alert" className="flex items-center justify-center gap-2 bg-bad px-4 py-2 text-center text-sm font-medium text-white">
          <Icon name="alert" /> Kill switch active — all autonomous execution is paused. <Link className="underline underline-offset-2" href="/settings">Settings</Link>
        </div>
      )}
      {system.data?.dev_login_enabled && (
        <div className="border-b border-warn/20 bg-warn/10 px-4 py-1 text-center text-[11.5px] font-medium text-warn">Development login is enabled — never run this configuration in production.</div>
      )}
      <div className="flex min-h-screen">
        <nav aria-label="Primary" className={cx("fixed inset-y-0 left-0 z-30 flex w-64 shrink-0 flex-col border-r border-line bg-panel/95 backdrop-blur transition-transform lg:sticky lg:top-0 lg:h-screen lg:translate-x-0",
          open ? "translate-x-0 shadow-pop" : "-translate-x-full")}>
          <div className="flex items-center gap-3 px-5 pb-3 pt-5">
            <BrandMark size={34} />
            <div className="min-w-0">
              <p className="text-[15px] font-semibold tracking-[.02em]">OMNIBRAIN</p>
              <p className="text-[11px] text-mute">v2.0 · governed intelligence</p>
            </div>
            <button className="ml-auto rounded-lg p-1.5 text-mute hover:bg-bg-2 lg:hidden" onClick={() => setOpen(false)} aria-label="Close navigation"><Icon name="x" /></button>
          </div>
          <div className="px-3 pb-2">
            <button onClick={() => setPalette(true)} className="flex w-full items-center gap-2 rounded-lg border border-line bg-bg-2/60 px-3 py-2 text-left text-[13px] text-mute transition hover:border-line-strong hover:text-ink">
              <Icon name="search" size={15} /><span className="flex-1">Jump to…</span>
              <kbd className="rounded border border-line bg-panel px-1.5 font-mono text-[10px]">Ctrl K</kbd>
            </button>
          </div>
          <div className="flex-1 overflow-y-auto px-3 pb-3">
            {NAV.map((g) => (
              <div key={g.group} className="pt-3">
                <p className="px-3 pb-1.5 text-[10.5px] font-semibold uppercase tracking-[.09em] text-mute/80">{g.group}</p>
                <ul className="space-y-0.5">
                  {g.items.map((i) => {
                    const active = isActive(i.href, path);
                    return (
                      <li key={i.key}>
                        <Link href={i.href} aria-current={active ? "page" : undefined}
                          className={cx("group relative flex items-center gap-2.5 rounded-lg px-3 py-[7px] text-[13.5px] transition-colors",
                            active ? "bg-accent/10 font-semibold text-accent" : "text-ink/80 hover:bg-bg-2 hover:text-ink")}>
                          {active && <span aria-hidden className="brand-gradient absolute -left-3 top-1/2 h-5 w-[3px] -translate-y-1/2 rounded-r-full" />}
                          <Icon name={i.icon} size={16} className={active ? "text-accent" : "text-mute group-hover:text-ink"} />
                          <span className="flex-1 truncate">{i.label}</span>
                          {i.key === "appr" && pending > 0 && <Badge tone="warn">{pending}</Badge>}
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </div>
            ))}
          </div>
          <div className="border-t border-line p-3">
            <div className="flex items-center gap-2.5 rounded-xl px-2 py-1.5">
              <span aria-hidden className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-accent/15 text-[13px] font-semibold uppercase text-accent">{email.slice(0, 1) || "·"}</span>
              <div className="min-w-0 flex-1">
                <p className="truncate text-[12.5px] font-medium">{email || "…"}</p>
                <p className="text-[11px] capitalize text-mute">{me.data?.role || ""}</p>
              </div>
              <button className="rounded-lg p-1.5 text-mute transition hover:bg-bg-2 hover:text-ink" title="Sign out"
                onClick={async () => { await api("/v1/auth/logout", { method: "POST" }).catch(() => {}); router.push("/login"); }}>
                <Icon name="logout" /><span className="sr-only">Sign out</span>
              </button>
            </div>
          </div>
        </nav>
        {open && <div className="fixed inset-0 z-20 bg-[rgb(8_10_20/.4)] backdrop-blur-[1px] lg:hidden" onClick={() => setOpen(false)} aria-hidden />}
        <div className="flex min-w-0 flex-1 flex-col">
          <header className="sticky top-0 z-10 flex flex-wrap items-center gap-2 border-b border-line bg-panel/75 px-3 py-2.5 backdrop-blur-xl sm:px-5">
            <button className="rounded-lg border border-line p-1.5 lg:hidden" onClick={() => setOpen(true)} aria-label="Open navigation"><Icon name="menu" /></button>
            <div className="hidden items-center gap-1.5 text-[13px] text-mute md:flex">
              <span>{current?.group || "Workspace"}</span><Icon name="chevron" size={14} /><span className="font-medium text-ink">{current?.label || "Detail"}</span>
            </div>
            <div className="flex items-center gap-1.5 md:ml-4">
              <span className="hidden h-8 w-8 place-items-center rounded-lg border border-line bg-panel-2 text-mute sm:grid" aria-hidden><Icon name="building" size={15} /></span>
              <label className="sr-only" htmlFor="scope-company">Company scope</label>
              <select id="scope-company" value={scope.companyId || ""} onChange={(e) => setScope({ companyId: e.target.value || null, projectId: null })}
                className="h-8 max-w-[9.5rem] rounded-lg sm:max-w-[15rem] border border-line bg-panel-2 px-2.5 text-[13px] font-medium outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15"
                title="Active company scope — every task, retrieval and memory read is scoped to it">
                {(companies.data || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </select>
            </div>
            <div className="ml-auto flex items-center gap-2">
              {mode && <span title={`Model routing: ${mode}. ${system.data?.model?.providers_configured?.length ? "" : "No provider API key configured."}`}><ModeBadge mode={mode === "live" ? "live" : "mock"} /></span>}
              {system.data?.sandbox?.status !== "ok" && system.data && <Badge tone="bad">sandbox unreachable</Badge>}
              <Link href="/approvals" className="relative grid h-8 w-8 place-items-center rounded-lg border border-line bg-panel-2 text-mute transition hover:text-ink" title={`${pending} approvals pending`}>
                <Icon name="bell" size={15} /><span className="sr-only">{pending} approvals pending</span>
                {pending > 0 && <span aria-hidden className="absolute -right-1 -top-1 grid h-4 min-w-4 place-items-center rounded-full bg-warn px-1 text-[10px] font-bold text-white dark:text-black">{pending}</span>}
              </Link>
              <button onClick={toggle} className="grid h-8 w-8 place-items-center rounded-lg border border-line bg-panel-2 text-mute transition hover:text-ink" aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}>
                <Icon name={theme === "dark" ? "sun" : "moon"} size={15} />
              </button>
            </div>
          </header>
          <main id="main" className="mx-auto w-full max-w-[1440px] flex-1 px-3 py-5 sm:px-6 sm:py-7">{children}</main>
        </div>
      </div>
      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </ScopeCtx.Provider>
  );
}

export function PageHeader({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="animate-in mb-6 flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-[22px] font-semibold leading-tight tracking-[-0.02em] sm:text-[26px]">{title}</h1>
        {sub && <p className="mt-1 max-w-3xl text-[13.5px] text-mute">{sub}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}
