"use client";
import { useState } from "react";
import { PageHeader } from "@/components/shell";
import { Badge, Button, Card, ErrorCard, inputCls, Loadable, Status, Table, Td, useToast } from "@/components/ui";
import { api, useApi } from "@/lib/api";
import { ago } from "@/lib/format";

export default function Users() {
  const u = useApi<any>("/v1/users");
  const [inv, setInv] = useState({ email: "", role: "member" });
  const [grant, setGrant] = useState<any>({});
  const [err, setErr] = useState<Error>();
  const [toast, show] = useToast();
  const act = async (fn: () => Promise<unknown>, m: string) => { setErr(undefined); try { await fn(); show(m, "good"); u.reload(); } catch (e) { setErr(e as Error); } };
  return (
    <div>
      {toast}
      <PageHeader title="Users & Permissions" sub="Users → roles → company grants. v1 is single-owner; roles, per-company grants and approval limits are enforced server-side as the v2 foundation." />
      <ErrorCard error={err} />
      <Loadable state={u} what="Users" rows={6}>
        {(x) => (
          <div className="space-y-4">
            <p className="text-xs text-mute">{x.mode}</p>
            <Card title="Users">
              {x.users.length === 1 && <p className="mb-2 text-sm text-mute">Only the owner. Invite collaborators below when you move beyond single-owner use.</p>}
              <Table head={["User", "Role", "Status", "Approval limit", "Company grants", "Last login", ""]}>{x.users.map((m: any) => (
                <tr key={m.id}><Td>{m.email}</Td>
                  <Td>{m.role === "owner" ? <Badge tone="accent">owner</Badge> : <select aria-label={`Role for ${m.email}`} className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={m.role} onChange={(e) => act(() => api(`/v1/users/${m.id}`, { method: "PATCH", json: { role: e.target.value } }), "Role changed")}>{x.roles.filter((r: string) => r !== "owner").map((r: string) => <option key={r}>{r}</option>)}</select>}</Td>
                  <Td><Status value={m.status} /></Td><Td>{m.approval_limit_inr ? `₹${Number(m.approval_limit_inr).toLocaleString("en-IN")}` : m.role === "owner" ? "unlimited" : "—"}</Td>
                  <Td className="text-xs">{(m.grants || []).map((g: any) => <span key={g.company_id} className="mr-1 inline-flex items-center gap-1">{x.companies.find((c: any) => c.id === g.company_id)?.name}: {g.role}
                    <button aria-label="Revoke grant" className="text-bad" onClick={() => act(() => api(`/v1/users/${m.id}/grants/${g.company_id}`, { method: "DELETE" }), "Grant revoked")}>×</button></span>)}
                    {m.role !== "owner" && <span className="inline-flex gap-1"><select aria-label="Company" className="rounded-lg border border-line bg-panel-2 px-2.5 py-1.5 text-[13px] text-ink outline-none transition hover:border-line-strong focus:border-accent focus:ring-4 focus:ring-accent/15" value={grant[m.id]?.company || ""} onChange={(e) => setGrant({ ...grant, [m.id]: { ...grant[m.id], company: e.target.value } })}><option value="">+ grant…</option>{x.companies.map((c: any) => <option key={c.id} value={c.id}>{c.name}</option>)}</select>
                      {grant[m.id]?.company && <Button variant="ghost" onClick={() => act(() => api(`/v1/users/${m.id}/grants`, { method: "PUT", json: { company_id: grant[m.id].company, role: "member" } }), "Grant added")}>Add</Button>}</span>}</Td>
                  <Td className="text-xs">{ago(m.last_login_at)}</Td>
                  <Td>{m.role !== "owner" && (m.status === "active" ? <Button variant="ghost" onClick={() => act(() => api(`/v1/users/${m.id}`, { method: "PATCH", json: { status: "suspended" } }), "Suspended; sessions revoked")}>Suspend</Button>
                    : <Button variant="ghost" onClick={() => act(() => api(`/v1/users/${m.id}`, { method: "PATCH", json: { status: "active" } }), "Reactivated")}>Reactivate</Button>)}</Td></tr>))}</Table>
            </Card>
            <Card title="Invite">
              <form className="grid gap-2 sm:grid-cols-[1fr_10rem_auto]" onSubmit={(e) => { e.preventDefault(); act(async () => { const r = await api<any>("/v1/users/invite", { json: { email: inv.email, role: inv.role } }); show(`${r.delivery} Link: ${r.accept_path}`, "warn"); }, "Invitation created"); }}>
                <input aria-label="Email" type="email" required className={inputCls} value={inv.email} onChange={(e) => setInv({ ...inv, email: e.target.value })} placeholder="colleague@company.com" />
                <select aria-label="Role" className={inputCls} value={inv.role} onChange={(e) => setInv({ ...inv, role: e.target.value })}>{x.roles.filter((r: string) => r !== "owner").map((r: string) => <option key={r}>{r}</option>)}</select>
                <Button type="submit" variant="primary">Invite</Button>
              </form>
              <ul className="mt-3 space-y-1 text-sm">{x.invitations.map((i: any) => <li key={i.id}><Status value={i.status === "pending" ? "invited" : i.status} /> {i.email} · {i.role} · expires {ago(i.expires_at)} {i.status === "pending" && <Button variant="ghost" onClick={() => act(() => api(`/v1/users/invitations/${i.id}/revoke`, { method: "POST" }), "Invitation revoked")}>Revoke</Button>}</li>)}</ul>
            </Card>
          </div>
        )}
      </Loadable>
    </div>
  );
}
