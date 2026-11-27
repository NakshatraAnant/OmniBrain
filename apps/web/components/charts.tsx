"use client";
// Dependency-free SVG charts with labels, titles and empty states.
import { useId } from "react";

export function Sparkline({ values, width = 120, height = 32, label }: { values: number[]; width?: number; height?: number; label: string }) {
  const gid = useId().replace(/:/g, "");
  if (!values.length) return <span className="text-xs text-mute">no data</span>;
  const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const xy = values.map((v, i) => [(i / Math.max(1, values.length - 1)) * width, height - ((v - min) / span) * (height - 6) - 3] as const);
  const line = xy.map((p) => p.join(",")).join(" ");
  const area = `0,${height} ${line} ${width},${height}`;
  const last = xy.at(-1)!;
  return (
    <svg width={width} height={height} role="img" aria-label={`${label}: ${values.join(", ")}`} className="overflow-visible">
      <title>{label}</title>
      <defs>
        <linearGradient id={`sg${gid}`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="rgb(var(--accent))" stopOpacity=".28" />
          <stop offset="100%" stopColor="rgb(var(--accent))" stopOpacity="0" />
        </linearGradient>
      </defs>
      <polygon points={area} fill={`url(#sg${gid})`} />
      <polyline points={line} fill="none" stroke="rgb(var(--accent))" strokeWidth={1.75} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={last[0]} cy={last[1]} r={2.5} fill="rgb(var(--panel))" stroke="rgb(var(--accent))" strokeWidth={1.5} />
    </svg>
  );
}

export function Bars({ data, unit = "", label }: { data: { label: string; value: number }[]; unit?: string; label: string }) {
  if (!data.length || data.every((d) => !d.value)) return <p className="text-sm text-mute">No data for this period.</p>;
  const max = Math.max(...data.map((d) => d.value)) || 1;
  return (
    <figure aria-label={label} className="space-y-2">
      {data.map((d) => (
        <div key={d.label} className="grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-3 text-xs">
          <span className="truncate text-mute" title={d.label}>{d.label}</span>
          <div className="h-2 overflow-hidden rounded-full bg-bg-2"><div className="brand-gradient h-2 rounded-full transition-[width] duration-500" style={{ width: `${Math.max(2, (d.value / max) * 100)}%` }} /></div>
          <span className="font-medium tabular-nums">{unit}{d.value.toFixed(unit === "$" ? 4 : 2)}</span>
        </div>
      ))}
    </figure>
  );
}

export function Gauge({ value, max, label, warnAt = 0.8 }: { value: number; max?: number | null; label: string; warnAt?: number }) {
  if (!max) return <p className="text-sm text-mute">{label}: no cap set</p>;
  const r = Math.min(1, value / max);
  const color = r >= 1 ? "var(--bad)" : r >= warnAt ? "var(--warn)" : "var(--good)";
  return (
    <div role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value}>
      <div className="flex justify-between text-xs text-mute"><span>{label}</span><span className="font-semibold tabular-nums text-ink">{(r * 100).toFixed(0)}%</span></div>
      <div className="mt-1.5 h-2.5 overflow-hidden rounded-full bg-bg-2"><div className="h-2.5 rounded-full transition-[width] duration-500" style={{ width: `${Math.max(1.5, r * 100)}%`, background: `rgb(${color})` }} /></div>
    </div>
  );
}

export function LineChart({ points, label, height = 160 }: { points: { x: string; y: number }[]; label: string; height?: number }) {
  const gid = useId().replace(/:/g, "");
  if (points.length < 2) return <p className="text-sm text-mute">Not enough runs to chart a trend yet.</p>;
  const w = 560, pad = 30;
  const max = Math.max(...points.map((p) => p.y), 1), min = Math.min(...points.map((p) => p.y), 0);
  const span = max - min || 1;
  const xy = points.map((p, i) => [pad + (i / (points.length - 1)) * (w - pad * 2), height - pad - ((p.y - min) / span) * (height - pad * 2)] as const);
  const line = xy.map((p) => p.join(",")).join(" ");
  return (
    <svg viewBox={`0 0 ${w} ${height}`} role="img" aria-label={label} className="w-full">
      <title>{label}</title>
      <defs>
        <linearGradient id={`lg${gid}`} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="rgb(var(--accent))" stopOpacity=".22" />
          <stop offset="100%" stopColor="rgb(var(--accent))" stopOpacity="0" />
        </linearGradient>
      </defs>
      {[0, 0.5, 1].map((f) => <line key={f} x1={pad} x2={w - pad} y1={pad + f * (height - pad * 2)} y2={pad + f * (height - pad * 2)} stroke="rgb(var(--line))" strokeDasharray={f === 1 ? undefined : "3 4"} />)}
      <text x={4} y={pad + 3} fontSize="10" fill="rgb(var(--mute))">{max.toFixed(2)}</text>
      <text x={4} y={height - pad + 3} fontSize="10" fill="rgb(var(--mute))">{min.toFixed(2)}</text>
      <polygon points={`${xy[0][0]},${height - pad} ${line} ${xy.at(-1)![0]},${height - pad}`} fill={`url(#lg${gid})`} />
      <polyline points={line} fill="none" stroke="rgb(var(--accent))" strokeWidth={2.25} strokeLinejoin="round" strokeLinecap="round" />
      {xy.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={3.5} fill="rgb(var(--panel))" stroke="rgb(var(--accent))" strokeWidth={2}><title>{`${points[i].x}: ${points[i].y}`}</title></circle>)}
    </svg>
  );
}
