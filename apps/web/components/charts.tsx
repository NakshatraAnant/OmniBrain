"use client";
// Dependency-free SVG charts with labels, titles and empty states.

export function Sparkline({ values, width = 120, height = 32, label }: { values: number[]; width?: number; height?: number; label: string }) {
  if (!values.length) return <span className="text-xs text-mute">no data</span>;
  const min = Math.min(...values), max = Math.max(...values), span = max - min || 1;
  const pts = values.map((v, i) => `${(i / Math.max(1, values.length - 1)) * width},${height - ((v - min) / span) * (height - 4) - 2}`).join(" ");
  return (
    <svg width={width} height={height} role="img" aria-label={`${label}: ${values.join(", ")}`} className="overflow-visible">
      <title>{label}</title>
      <polyline points={pts} fill="none" stroke="rgb(var(--accent))" strokeWidth={1.75} strokeLinejoin="round" />
    </svg>
  );
}

export function Bars({ data, unit = "", label }: { data: { label: string; value: number }[]; unit?: string; label: string }) {
  if (!data.length || data.every((d) => !d.value)) return <p className="text-sm text-mute">No data for this period.</p>;
  const max = Math.max(...data.map((d) => d.value)) || 1;
  return (
    <figure aria-label={label} className="space-y-1.5">
      {data.map((d) => (
        <div key={d.label} className="grid grid-cols-[minmax(0,10rem)_1fr_auto] items-center gap-2 text-xs">
          <span className="truncate text-mute" title={d.label}>{d.label}</span>
          <div className="h-2.5 rounded bg-line/60"><div className="h-2.5 rounded bg-accent" style={{ width: `${(d.value / max) * 100}%` }} /></div>
          <span className="tabular-nums">{unit}{d.value.toFixed(unit === "$" ? 4 : 2)}</span>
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
      <div className="flex justify-between text-xs text-mute"><span>{label}</span><span className="tabular-nums">{(r * 100).toFixed(0)}%</span></div>
      <div className="mt-1 h-3 rounded bg-line/60"><div className="h-3 rounded" style={{ width: `${r * 100}%`, background: `rgb(${color})` }} /></div>
    </div>
  );
}

export function LineChart({ points, label, height = 140 }: { points: { x: string; y: number }[]; label: string; height?: number }) {
  if (points.length < 2) return <p className="text-sm text-mute">Not enough runs to chart a trend yet.</p>;
  const w = 560, pad = 28;
  const max = Math.max(...points.map((p) => p.y), 1), min = Math.min(...points.map((p) => p.y), 0);
  const span = max - min || 1;
  const xy = points.map((p, i) => [pad + (i / (points.length - 1)) * (w - pad * 2), height - pad - ((p.y - min) / span) * (height - pad * 2)] as const);
  return (
    <svg viewBox={`0 0 ${w} ${height}`} role="img" aria-label={label} className="w-full">
      <title>{label}</title>
      <line x1={pad} x2={w - pad} y1={height - pad} y2={height - pad} stroke="rgb(var(--line))" />
      <text x={4} y={pad} fontSize="10" fill="rgb(var(--mute))">{max.toFixed(2)}</text>
      <text x={4} y={height - pad} fontSize="10" fill="rgb(var(--mute))">{min.toFixed(2)}</text>
      <polyline points={xy.map((p) => p.join(",")).join(" ")} fill="none" stroke="rgb(var(--accent))" strokeWidth={2} />
      {xy.map(([x, y], i) => <circle key={i} cx={x} cy={y} r={3} fill="rgb(var(--accent))"><title>{`${points[i].x}: ${points[i].y}`}</title></circle>)}
    </svg>
  );
}
