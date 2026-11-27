"use client";
import { useRef, useState } from "react";
import { PageHeader, useScope } from "@/components/shell";
import { Badge, Button, Card, Confirm, Drawer, Empty, ErrorCard, inputCls, Loadable, Skeleton, Status, Table, Td, Tabs, useToast } from "@/components/ui";
import { api, qs, useApi } from "@/lib/api";
import { ago, dt, short } from "@/lib/format";

export default function Knowledge() {
  const { scope } = useScope();
  const [collection, setCollection] = useState("");
  const [tab, setTab] = useState("docs");
  const cols = useApi<any[]>("/v1/collections");
  const docs = useApi<any[]>(`/v1/documents${qs({ collection, company_id: scope.companyId })}`, 4000);
  const contra = useApi<any[]>("/v1/contradictions");
  const [preview, setPreview] = useState<string | null>(null);
  const [del, setDel] = useState<any>(null);
  const [toast, show] = useToast();
  const [err, setErr] = useState<Error>();
  const [q, setQ] = useState("");
  const [hits, setHits] = useState<any[] | null>(null);
  const [up, setUp] = useState({ collection: "", licence: "internal", credibility: "B", scope: "company" });
  const [uploading, setUploading] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const act = async (fn: () => Promise<unknown>, m: string) => { setErr(undefined); try { await fn(); show(m, "good"); docs.reload(); cols.reload(); contra.reload(); } catch (e) { setErr(e as Error); } };
  const upload = async (f: File) => {
    setUploading(true); setErr(undefined);
    try {
      const fd = new FormData();
      fd.set("file", f); fd.set("collection", up.collection || (up.scope === "company" ? `company.${scope.companyId}` : "curriculum.owner"));
      if (up.scope === "company" && scope.companyId) fd.set("company_id", scope.companyId);
      fd.set("licence", up.licence); fd.set("credibility", up.credibility);
      const r = await api<any>("/v1/documents", { method: "POST", body: fd });
      show(r.deduplicated ? "Identical content already ingested (content-hash dedupe)" : "Upload accepted — ingestion running", r.deduplicated ? "warn" : "good");
      docs.reload(); cols.reload();
    } catch (e) { setErr(e as Error); } finally { setUploading(false); }
  };
  return (
    <div>
      {toast}
      <PageHeader title="Knowledge Library" sub="Collections → documents → versions → freshness. Hybrid retrieval (pgvector + full-text + RRF) with citations and scope enforcement." />
      <ErrorCard error={err} />
      <div className="grid gap-4 lg:grid-cols-[15rem_minmax(0,1fr)]">
        <Card title="Collections">
          <ul className="-mx-2 text-sm">
            <li><button onClick={() => setCollection("")} className={`w-full rounded px-2 py-1 text-left hover:bg-bg ${!collection ? "bg-accent/10" : ""}`}>All</button></li>
            {(cols.data || []).map((c) => <li key={c.name}><button onClick={() => setCollection(c.name)} className={`w-full rounded px-2 py-1 text-left hover:bg-bg ${collection === c.name ? "bg-accent/10" : ""}`}>
              <span className="break-all">{c.name}</span> <span className="text-xs text-mute">({c.ready}/{c.documents})</span></button></li>)}
          </ul>
        </Card>
        <div className="space-y-4">
          <Card title="Upload" actions={<span className="text-xs text-mute">PDF, DOCX, XLSX, CSV, MD, TXT, HTML, JSON · ≤ 25 MB</span>}>
            <div className="grid gap-2 sm:grid-cols-5">
              <select aria-label="Upload scope" className={inputCls} value={up.scope} onChange={(e) => setUp({ ...up, scope: e.target.value })}><option value="company">This company</option><option value="tenant">All companies (owner library)</option></select>
              <input aria-label="Collection" className={inputCls} placeholder="collection (optional)" value={up.collection} onChange={(e) => setUp({ ...up, collection: e.target.value })} />
              <select aria-label="Licence" className={inputCls} value={up.licence} onChange={(e) => setUp({ ...up, licence: e.target.value })}>{["internal", "owned", "cc-by", "public-domain", "copyright-quote-limited", "licensed-private"].map((l) => <option key={l}>{l}</option>)}</select>
              <select aria-label="Credibility" className={inputCls} value={up.credibility} onChange={(e) => setUp({ ...up, credibility: e.target.value })}>{["A", "B", "C", "D", "E"].map((l) => <option key={l} value={l}>grade {l}</option>)}</select>
              <input ref={file} type="file" hidden onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = ""; }} />
              <Button variant="primary" busy={uploading} onClick={() => file.current?.click()}>Upload document</Button>
            </div>
          </Card>
          <Tabs value={tab} onChange={setTab} tabs={[{ id: "docs", label: "Documents" }, { id: "search", label: "Search" }, { id: "contra", label: `Contradictions (${contra.data?.length ?? 0})` }]} />
          {tab === "docs" && (
            <Loadable state={docs} what="Documents" rows={6} empty={(d) => (d.length === 0 ? <Empty title="Upload first document">Documents are parsed, chunked, embedded and indexed; answers cite them.</Empty> : null)}>
              {(d) => (
                <Table head={["Document", "Status", "Collection", "Version", "Chunks", "Grade / licence", "Freshness", ""]} caption="Documents">
                  {d.map((x) => (
                    <tr key={x.id}>
                      <Td className="max-w-xs"><button className="text-left font-medium hover:underline" onClick={() => setPreview(x.id)}>{x.title}</button><p className="text-[11px] text-mute">{x.source_type} · {ago(x.updated_at)}</p></Td>
                      <Td>{x.status === "ingesting" ? <span className="inline-flex items-center gap-1"><span className="h-2 w-16 overflow-hidden rounded bg-line"><span className="block h-2 w-1/2 animate-pulse bg-accent" /></span><Status value="ingesting" /></span> : <Status value={x.status} />}
                        {x.error && <p className="mt-1 max-w-[14rem] text-[11px] text-bad">{x.error}</p>}</Td>
                      <Td className="break-all text-xs">{x.collection}{!x.company_id && <Badge>all companies</Badge>}</Td>
                      <Td>v{x.current_version}</Td><Td>{x.chunks}</Td>
                      <Td><Badge tone={x.credibility <= "B" ? "good" : "warn"}>{x.credibility}</Badge> <span className="text-xs">{x.licence}</span></Td>
                      <Td><Status value={x.stale ? "stale" : "fresh"} /></Td>
                      <Td className="whitespace-nowrap">
                        <Button variant="ghost" onClick={() => act(() => api(`/v1/documents/${x.id}/reingest`, { method: "POST", body: new FormData() }), "Re-ingestion started")}>Re-ingest</Button>
                        {x.status !== "retired" && <Button variant="ghost" onClick={() => act(() => api(`/v1/documents/${x.id}/retire`, { method: "POST" }), "Retired — excluded from retrieval")}>Retire</Button>}
                        <Button variant="ghost" onClick={() => setDel(x)}>Delete</Button>
                      </Td>
                    </tr>
                  ))}
                </Table>
              )}
            </Loadable>
          )}
          {tab === "search" && (
            <Card title="Hybrid search (scoped to current company + owner library)">
              <form className="flex gap-2" onSubmit={async (e) => { e.preventDefault(); setErr(undefined); try { setHits(await api(`/v1/search${qs({ q, company_id: scope.companyId, k: 10 })}`)); } catch (er) { setErr(er as Error); } }}>
                <input aria-label="Search query" className={inputCls} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. approval expiry for C5 actions" /><Button type="submit" variant="primary">Search</Button>
              </form>
              {hits && (hits.length === 0 ? <p className="mt-3 text-sm text-mute">No results in scope.</p> : (
                <ol className="mt-3 space-y-2">{hits.map((h, i) => (
                  <li key={h.chunk_id} className="rounded-xl border border-line bg-panel-2 p-3 text-sm"><p className="text-xs text-mute">#{i + 1} · score {h.score} · vector rank {h.vector_rank ?? "—"} · keyword rank {h.keyword_rank ?? "—"} · <Status value={h.freshness} /> · grade {h.credibility}</p>
                    <p className="text-xs font-medium">{h.source.title} › {h.source.section_path} (v{h.source.doc_version})</p><p className="mt-1 line-clamp-4 whitespace-pre-wrap">{h.text}</p></li>))}</ol>
              ))}
            </Card>
          )}
          {tab === "contra" && (
            <Loadable state={contra} what="Contradictions" empty={(c) => (c.length === 0 ? <Empty title="No open contradictions">On ingestion, near-neighbour chunks from other documents are compared for conflicting figures.</Empty> : null)}>
              {(c) => <div className="space-y-3">{c.map((x) => (
                <Card key={x.id} title={`Conflict: ${x.subject}`}>
                  <p className="text-sm">{x.description}</p>
                  <div className="mt-2 grid gap-2 md:grid-cols-2">{[["A", x.chunk_a, x.a_header, x.a_text], ["B", x.chunk_b, x.b_header, x.b_text]].map(([l, id, h, t]) => (
                    <div key={l} className="rounded-xl border border-line bg-panel-2 p-3 text-xs"><p className="font-medium">{l}: {h}</p><p className="mt-1 line-clamp-5">{t}</p>
                      <Button className="mt-2" onClick={() => act(() => api(`/v1/contradictions/${x.id}/resolve`, { json: { action: "prefer", winner_chunk: id } }), "Resolved — the other chunk is superseded")}>Prefer {l}</Button></div>))}</div>
                  <Button variant="ghost" className="mt-2" onClick={() => act(() => api(`/v1/contradictions/${x.id}/resolve`, { json: { action: "dismiss" } }), "Dismissed")}>Not a contradiction</Button>
                </Card>))}</div>}
            </Loadable>
          )}
        </div>
      </div>
      <Drawer open={!!preview} onClose={() => setPreview(null)} title="Document">{preview && <DocPreview id={preview} />}</Drawer>
      <Confirm open={!!del} danger title="Permanently delete document?" typed={del?.id} confirmText="Delete permanently" onCancel={() => setDel(null)}
        body={<>This deletes all versions, chunks and embeddings of <b>{del?.title}</b> and the stored file. It cannot be undone. Type the document id to confirm.</>}
        onConfirm={() => { const id = del.id; setDel(null); act(() => api(`/v1/documents/${id}${qs({ confirm: id })}`, { method: "DELETE" }), "Deleted; deletion certificate written to the audit log"); }} />
    </div>
  );
}

function DocPreview({ id }: { id: string }) {
  const d = useApi<any>(`/v1/documents/${id}`);
  const v = useApi<any[]>(`/v1/documents/${id}/versions`);
  if (!d.data) return <Skeleton rows={6} />;
  const x = d.data;
  return (
    <div className="space-y-3 text-sm">
      <p className="font-medium">{x.title}</p>
      <p className="text-xs text-mute">{x.source_uri} · {x.publisher || "—"} · fetched {dt(x.fetched_at)} · hash {x.content_hash?.slice(0, 16)} · {x.mime}</p>
      <div><p className="font-medium">Versions</p><ul className="text-xs">{(v.data || []).map((y) => <li key={y.id}>v{y.version} <Status value={y.status} /> · {y.chunk_count} chunks · {y.parser} · {dt(y.created_at)} {y.error && <span className="text-bad">{y.error}</span>}</li>)}</ul></div>
      <div><p className="font-medium">Chunks (first 40)</p><ul className="space-y-1">{x.preview.map((c: any) => <li key={c.id} className="rounded-lg border border-line bg-panel-2 p-2 text-xs"><p className="text-mute">#{c.seq} · {c.section_path || "—"} · {c.element} · {c.tokens} tok · {short(c.id)}</p><p className="line-clamp-3 whitespace-pre-wrap">{c.text}</p></li>)}</ul></div>
    </div>
  );
}
