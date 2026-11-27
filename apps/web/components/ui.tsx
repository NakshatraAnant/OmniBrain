"use client";
import { type ReactNode, useEffect, useId, useRef, useState } from "react";
import type { ApiError } from "@/lib/api";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function Card({ title, actions, children, className, id }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; id?: string }) {
  return (
    <section id={id} className={cx("surface animate-in", className)} aria-label={typeof title === "string" ? title : undefined}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-line/80 px-4 py-3">
          <h2 className="text-[13.5px] font-semibold tracking-[-0.005em]">{title}</h2>
          <div className="flex items-center gap-2">{actions}</div>
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

type Tone = "neutral" | "good" | "warn" | "bad" | "accent";
const toneCls: Record<Tone, string> = {
  neutral: "border-line bg-bg-2/60 text-mute", good: "border-good/25 text-good bg-good/10", warn: "border-warn/25 text-warn bg-warn/10",
  bad: "border-bad/25 text-bad bg-bad/10", accent: "border-accent/25 text-accent bg-accent/10",
};
export function Badge({ tone = "neutral", children, title }: { tone?: Tone; children: ReactNode; title?: string }) {
  return <span title={title} className={cx("inline-flex items-center gap-1 rounded-full border px-2 py-[1px] text-[11px] font-medium leading-[18px] whitespace-nowrap", toneCls[tone])}>{children}</span>;
}

const STATUS_TONE: Record<string, Tone> = {
  done: "good", verified: "good", approved: "good", connected: "good", healthy: "good", active: "good", passed: "good", ok: "good", fresh: "good",
  confirmed: "good", completed: "good", published: "good", allow: "good", normal: "good", ready: "good",
  running: "accent", planning: "accent", verifying: "accent", queued: "neutral", pending: "warn", awaiting_approval: "warn", waiting: "warn",
  likely: "accent", tentative: "warn", candidate: "warn", stale: "warn", degraded: "warn", warning: "warn", require_approval: "warn",
  "re-verification required": "warn", unverified: "neutral", draft: "neutral", blocked: "neutral", paused: "warn", invited: "warn",
  failed: "bad", rejected: "bad", expired: "bad", cancelled: "neutral", error: "bad", denied: "bad", deny: "bad", failing: "bad", revoked: "bad",
  disabled: "neutral", retired: "neutral", superseded: "neutral", capped: "bad", suspended: "bad", critical: "bad",
};
export function Status({ value }: { value?: string | null }) {
  if (!value) return <Badge>—</Badge>;
  const tone = STATUS_TONE[value] || "neutral";
  const live = ["running", "planning", "verifying"].includes(value);
  return (
    <Badge tone={tone}>
      <span aria-hidden className={cx("h-1.5 w-1.5 rounded-full bg-current", live && "animate-pulse")} />
      {value.replace(/_/g, " ")}
    </Badge>
  );
}

const AC_TONE: Record<string, Tone> = { C0: "neutral", C1: "neutral", C2: "accent", C3: "warn", C4: "warn", C5: "bad", C6: "bad", C7: "bad", C8: "bad" };
export function ActionClass({ value }: { value?: string }) {
  return <Badge tone={AC_TONE[value || "C0"]} title="Autonomy action class (14.8)">{value || "C0"}</Badge>;
}

export function ModeBadge({ mode }: { mode?: string }) {
  if (mode === "mock") return <Badge tone="warn" title="Deterministic mock — no real model or connector was used">MOCK</Badge>;
  if (mode === "simulation") return <Badge tone="neutral">SIMULATION</Badge>;
  if (mode === "live") return <Badge tone="good">LIVE</Badge>;
  return null;
}

export function Button({ children, onClick, variant = "default", disabled, type = "button", className, title, busy, ...rest }:
  { children: ReactNode; onClick?: () => void; variant?: "default" | "primary" | "danger" | "ghost"; disabled?: boolean; type?: "button" | "submit";
    className?: string; title?: string; busy?: boolean; "aria-label"?: string }) {
  const v = {
    default: "border-line bg-panel text-ink shadow-sm hover:border-line-strong hover:bg-panel-2",
    primary: "border-transparent brand-gradient text-white shadow-glow hover:brightness-110",
    danger: "border-transparent bg-bad text-white shadow-sm hover:brightness-110 dark:text-[rgb(20,8,8)]",
    ghost: "border-transparent text-mute hover:bg-bg-2 hover:text-ink",
  }[variant];
  return (
    <button type={type} title={title} onClick={onClick} disabled={disabled || busy} aria-busy={busy || undefined} {...rest}
      className={cx("inline-flex min-h-8 items-center justify-center gap-1.5 rounded-lg border px-3 py-1 text-[13px] font-medium transition-all active:scale-[.98] disabled:cursor-not-allowed disabled:opacity-50 disabled:shadow-none", v, className)}>
      {busy && <span className="h-3 w-3 animate-spin rounded-full border-2 border-current border-t-transparent" aria-hidden />}
      {children}
    </button>
  );
}

export function Skeleton({ rows = 3, className }: { rows?: number; className?: string }) {
  return <div className={cx("space-y-2", className)} aria-busy="true" aria-label="Loading">{Array.from({ length: rows }).map((_, i) => <div key={i} className="skeleton h-5" />)}</div>;
}

export function Empty({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="grid-dots rounded-xl border border-dashed border-line-strong/70 px-4 py-10 text-center">
      <span aria-hidden className="mx-auto mb-3 grid h-10 w-10 place-items-center rounded-full bg-accent/10 text-accent">
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round"><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" /></svg>
      </span>
      <p className="text-sm font-semibold">{title}</p>
      {children && <div className="mx-auto mt-1 max-w-md text-sm text-mute">{children}</div>}
      {action && <div className="mt-3">{action}</div>}
    </div>
  );
}

export function ErrorCard({ error, retry, what }: { error?: ApiError | Error | null; retry?: () => void; what?: string }) {
  if (!error) return null;
  const e = error as ApiError;
  return (
    <div role="alert" className="animate-in rounded-xl border border-bad/30 bg-bad/[.06] px-3.5 py-2.5 text-sm">
      <p className="font-medium text-bad">{what || "Something failed"}: {e.message}</p>
      {e.code && <p className="text-xs text-mute">code {e.code}{e.requestId ? ` · request ${e.requestId}` : ""}</p>}
      {retry && <Button className="mt-2" onClick={retry}>Retry</Button>}
    </div>
  );
}

export function Loadable<T>({ state, children, empty, what, rows }: { state: { data?: T; error?: ApiError; loading: boolean; reload: () => void };
  children: (d: T) => ReactNode; empty?: (d: T) => ReactNode | null; what?: string; rows?: number }) {
  if (state.error && !state.data) return <ErrorCard error={state.error} retry={state.reload} what={what} />;
  if (state.loading && !state.data) return <Skeleton rows={rows} />;
  if (state.data === undefined) return null;
  const e = empty?.(state.data);
  return <>{e ?? children(state.data)}</>;
}

export function Table({ head, children, caption }: { head: ReactNode[]; children: ReactNode; caption?: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead><tr className="border-b border-line text-left text-[11px] uppercase tracking-[.06em] text-mute">{head.map((h, i) => <th key={i} scope="col" className="whitespace-nowrap px-2.5 py-2 font-semibold">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-line/70 [&>tr]:transition-colors [&>tr:hover]:bg-bg-2/50">{children}</tbody>
      </table>
    </div>
  );
}
export const Td = ({ children, className, title }: { children?: ReactNode; className?: string; title?: string }) => (
  <td className={cx("px-2.5 py-2.5 align-top", className)} title={title}>{children}</td>
);

export function Tabs({ tabs, value, onChange }: { tabs: { id: string; label: ReactNode }[]; value: string; onChange: (id: string) => void }) {
  return (
    <div role="tablist" className="inline-flex max-w-full gap-1 overflow-x-auto rounded-xl border border-line bg-bg-2/70 p-1">
      {tabs.map((t) => (
        <button key={t.id} role="tab" aria-selected={value === t.id} onClick={() => onChange(t.id)}
          className={cx("whitespace-nowrap rounded-lg px-3 py-1.5 text-[13px] font-medium transition-colors",
            value === t.id ? "bg-panel text-ink shadow-sm" : "text-mute hover:text-ink")}>
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function Drawer({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    ref.current?.focus();
    return () => window.removeEventListener("keydown", k);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-40 flex justify-end bg-[rgb(8_10_20/.45)] backdrop-blur-[2px]" onClick={onClose}>
      <div ref={ref} tabIndex={-1} role="dialog" aria-modal="true" aria-label={typeof title === "string" ? title : "Details"} onClick={(e) => e.stopPropagation()}
        className="animate-in h-full w-full max-w-2xl overflow-y-auto border-l border-line bg-panel shadow-pop outline-none sm:rounded-l-2xl">
        <div className="sticky top-0 z-10 flex items-center justify-between border-b border-line bg-panel/90 px-5 py-3.5 backdrop-blur">
          <h2 className="text-sm font-semibold">{title}</h2>
          <Button variant="ghost" onClick={onClose} aria-label="Close">✕</Button>
        </div>
        <div className="p-4">{children}</div>
      </div>
    </div>
  );
}

export function Field({ label, children, hint }: { label: string; children: (id: string) => ReactNode; hint?: string }) {
  const id = useId();
  return (
    <div className="space-y-1">
      <label htmlFor={id} className="block text-[12px] font-medium text-mute">{label}</label>
      {children(id)}
      {hint && <p className="text-xs text-mute">{hint}</p>}
    </div>
  );
}
export const inputCls = "w-full rounded-lg border border-line bg-panel-2 px-3 py-2 text-sm text-ink outline-none transition placeholder:text-mute/70 hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15";
/** Compact control style for inline selects / number inputs. */
export const controlCls = "rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15";

const STAT_BAR: Record<Tone, string> = { neutral: "bg-line-strong", good: "bg-good", warn: "bg-warn", bad: "bg-bad", accent: "brand-gradient" };
export function Stat({ label, value, sub, tone, icon }: { label: string; value: ReactNode; sub?: ReactNode; tone?: Tone; icon?: ReactNode }) {
  const t = tone || "neutral";
  return (
    <div className="surface animate-in relative overflow-hidden p-4">
      <span aria-hidden className={cx("absolute inset-x-0 top-0 h-[3px] opacity-80", STAT_BAR[t])} />
      <div className="flex items-start justify-between gap-2">
        <p className="text-[12px] font-medium text-mute">{label}</p>
        {icon && <span aria-hidden className={cx("grid h-7 w-7 place-items-center rounded-lg border", t === "neutral" ? "border-line bg-bg-2 text-mute" : toneCls[t])}>{icon}</span>}
      </div>
      <p className={cx("mt-1 text-[26px] font-semibold leading-tight tracking-tight tabular-nums",
        t !== "neutral" && { good: "text-good", warn: "text-warn", bad: "text-bad", accent: "text-accent" }[t])}>{value}</p>
      {sub && <p className="mt-0.5 text-xs text-mute">{sub}</p>}
    </div>
  );
}

/** Announces status changes to assistive technology (WCAG live region). */
export function LiveRegion({ message }: { message: string }) {
  return <div aria-live="polite" role="status" className="sr-only">{message}</div>;
}

export function useToast(): [ReactNode, (m: string, tone?: Tone) => void] {
  const [t, setT] = useState<{ m: string; tone: Tone } | null>(null);
  useEffect(() => {
    if (!t) return;
    const h = setTimeout(() => setT(null), 4000);
    return () => clearTimeout(h);
  }, [t]);
  const node = t ? (
    <div role="status" aria-live="polite" className={cx("animate-in fixed bottom-4 right-4 z-50 max-w-sm rounded-xl border bg-panel px-4 py-2.5 text-sm font-medium shadow-pop", toneCls[t.tone])}>{t.m}</div>
  ) : null;
  return [node, (m: string, tone: Tone = "neutral") => setT({ m, tone })];
}

export function Confirm({ open, title, body, confirmText, typed, onConfirm, onCancel, danger }: { open: boolean; title: string; body: ReactNode;
  confirmText: string; typed?: string; onConfirm: () => void; onCancel: () => void; danger?: boolean }) {
  const [v, setV] = useState("");
  useEffect(() => { if (open) setV(""); }, [open]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-[rgb(8_10_20/.5)] p-4 backdrop-blur-[2px]" onClick={onCancel}>
      <div role="alertdialog" aria-modal="true" aria-label={title} onClick={(e) => e.stopPropagation()} className="animate-in w-full max-w-md rounded-2xl border border-line bg-panel p-5 shadow-pop">
        <h2 className="font-semibold">{title}</h2>
        <div className="mt-2 text-sm text-mute">{body}</div>
        {typed && <input autoFocus aria-label={`Type ${typed} to confirm`} placeholder={typed} value={v} onChange={(e) => setV(e.target.value)} className={cx(inputCls, "mt-3 font-mono")} />}
        <div className="mt-4 flex justify-end gap-2">
          <Button onClick={onCancel}>Cancel</Button>
          <Button variant={danger ? "danger" : "primary"} disabled={!!typed && v !== typed} onClick={onConfirm}>{confirmText}</Button>
        </div>
      </div>
    </div>
  );
}
