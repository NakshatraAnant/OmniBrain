// Display helpers. Formatting only — never arithmetic that feeds a deliverable.
export const usd = (v: number | null | undefined, d = 4): string => (v === null || v === undefined ? "—" : `$${Number(v).toFixed(d)}`);
export const inr = (v: number | null | undefined): string => (v === null || v === undefined ? "—" : `₹${Number(v).toLocaleString("en-IN")}`);
export const num = (v: number | null | undefined, d = 2): string =>
  v === null || v === undefined ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d });
export const pct = (v: number | null | undefined, d = 1): string => (v === null || v === undefined ? "—" : `${(Number(v) * 100).toFixed(d)}%`);

export function ago(iso?: string | null): string {
  if (!iso) return "—";
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 0) return `in ${fmtDur(-s)}`;
  return `${fmtDur(s)} ago`;
}
function fmtDur(s: number): string {
  if (s < 60) return `${Math.round(s)}s`;
  if (s < 3600) return `${Math.round(s / 60)}m`;
  if (s < 86400) return `${Math.round(s / 3600)}h`;
  return `${Math.round(s / 86400)}d`;
}
export const dt = (iso?: string | null): string => (iso ? new Date(iso).toLocaleString("en-IN", { dateStyle: "medium", timeStyle: "short" }) : "—");
export const short = (id?: string | null): string => (id ? id.slice(0, 8) : "—");

/** Tiny, safe markdown renderer for deliverables (headings, bullets, bold, code) — escapes all HTML first (XSS). */
export function md(src: string): string {
  const esc = src.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  const lines = esc.split("\n");
  const out: string[] = [];
  let inList = false;
  for (const raw of lines) {
    let l = raw.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>").replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/_(.+?)_/g, "<em>$1</em>").replace(/\[S(\d+)\]/g, '<sup class="text-accent font-mono">[S$1]</sup>');
    const bullet = /^\s*[-*] (.*)/.exec(l);
    if (bullet) {
      if (!inList) { out.push("<ul>"); inList = true; }
      out.push(`<li>${bullet[1]}</li>`);
      continue;
    }
    if (inList) { out.push("</ul>"); inList = false; }
    const h = /^(#{1,6}) (.*)/.exec(l);
    if (h) l = `<h3>${h[2]}</h3>`;
    else if (l.trim() === "---") l = "<hr/>";
    else if (l.trim()) l = `<p>${l}</p>`;
    out.push(l);
  }
  if (inList) out.push("</ul>");
  return out.join("");
}
