import { useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { motion } from "motion/react";
import clsx from "clsx";
import { ArrowLeft, Check, FileSpreadsheet, RefreshCw, Upload, X } from "lucide-react";
import { api, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { fmtDate, fmtDateTime, inr } from "../lib/format";
import { Badge, Button, Callout, Card, EmptyState, ErrorState, PageHeader, Segmented, Skeleton, StatusBadge, useToast } from "../components/ui";

const ORDER = ["matched", "partially_matched", "mismatch", "needs_review", "missing_in_books", "missing_in_imported"];
const COLORS: Record<string, string> = { matched: "bg-good", partially_matched: "bg-azure", mismatch: "bg-bad", needs_review: "bg-warn", missing_in_books: "bg-amber-600", missing_in_imported: "bg-violet-400" };

export default function Gst({ view }: { view: "list" | "import" | "batch" }) {
  if (view === "import") return <ImportView />;
  if (view === "batch") return <BatchView />;
  return <ListView />;
}

function SummaryBar({ summary }: { summary: Record<string, number> }) {
  const total = Object.values(summary).reduce((a, b) => a + b, 0) || 1;
  return (
    <div>
      <div className="flex h-2.5 overflow-hidden rounded-full bg-ink-750">
        {ORDER.filter((k) => summary[k]).map((k) => (
          <motion.div key={k} initial={{ width: 0 }} animate={{ width: `${(summary[k] / total) * 100}%` }} transition={{ duration: 0.8 }} className={COLORS[k]} title={`${k}: ${summary[k]}`} />
        ))}
      </div>
      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-ink-400">
        {ORDER.filter((k) => summary[k]).map((k) => <span key={k} className="flex items-center gap-1.5"><span className={clsx("size-2 rounded-full", COLORS[k])} />{k.replace(/_/g, " ")} <span className="num text-ink-200">{summary[k]}</span></span>)}
      </div>
    </div>
  );
}

function ListView() {
  const { can } = useAuth();
  const { data, error, loading, reload } = useApi<any[]>("/gst/reconciliation");
  return (
    <div>
      <PageHeader eyebrow="GST" title="GST & Reconciliation" sub="Compare confirmed purchase invoices with GSTR-2B files you download from the GST portal."
        actions={can("gst:write") && <Link to="/app/gst/import"><Button icon={<Upload className="size-4" />}>Import GSTR-2B</Button></Link>} />
      <Callout className="mb-5">VyaparAI does not connect to the GST portal. Download GSTR-2B (Excel) from the portal and import it here. A GSTIN format check does not prove a registration is active.</Callout>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading ? <Skeleton className="h-40" /> : !data?.length ? (
        <Card><EmptyState icon={<FileSpreadsheet className="size-5" />} title="No GSTR-2B imported yet"
          action={can("gst:write") && <Link to="/app/gst/import"><Button size="sm">Import a file</Button></Link>}>Import a GSTR-2B file to see which invoices match what your suppliers reported.</EmptyState></Card>
      ) : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.map((b) => (
            <Link key={b.id} to={`/app/gst/${b.id}`}>
              <Card interactive>
                <div className="mb-4 flex items-start justify-between">
                  <div><p className="font-medium">{b.period ?? "Unknown period"}</p><p className="text-xs text-ink-400">{b.filename} · {b.row_count} rows · {fmtDateTime(b.created_at)}</p></div>
                  <FileSpreadsheet className="size-5 text-ink-400" />
                </div>
                <SummaryBar summary={b.summary} />
              </Card>
            </Link>
          ))}
        </div>
      )}
    </div>
  );
}

function ImportView() {
  const nav = useNavigate();
  const toast = useToast();
  const ref = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  async function go() {
    if (!file) return;
    setBusy(true); setErr(null);
    try {
      const fd = new FormData();
      fd.append("file", file);
      const r = await api<any>("/gst/import", { form: fd, method: "POST" });
      toast(`Imported ${r.rows} rows and reconciled`, "good");
      nav(`/app/gst/${r.batch_id}`);
    } catch (e) { setErr(errorText(e)); } finally { setBusy(false); }
  }
  return (
    <div className="mx-auto max-w-2xl">
      <Link to="/app/gst" className="mb-3 inline-flex items-center gap-1 text-xs text-ink-400 hover:text-ink-200"><ArrowLeft className="size-3.5" />GST</Link>
      <PageHeader title="Import GSTR-2B" sub="Excel (.xlsx, B2B sheet) or CSV. Columns are detected automatically." />
      <Card>
        <div className="flex flex-col items-center gap-3 rounded-xl border-2 border-dashed border-ink-600 py-12 text-center">
          <FileSpreadsheet className="size-8 text-cyan" />
          <p className="text-sm">{file ? file.name : "No file chosen"}</p>
          <Button variant="outline" onClick={() => ref.current?.click()}>Choose file</Button>
          <input ref={ref} type="file" accept=".csv,.xlsx" className="sr-only" aria-label="GSTR-2B file" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
        </div>
        {err && <Callout t="bad" className="mt-4">{err}</Callout>}
        <div className="mt-5 flex items-center justify-between">
          <p className="text-xs text-ink-400">Needed columns: GSTIN of supplier, invoice number, invoice date. Amount columns improve matching.</p>
          <Button disabled={!file} loading={busy} onClick={go}>Import & reconcile</Button>
        </div>
      </Card>
    </div>
  );
}

function BatchView() {
  const { batchId } = useParams();
  const { can } = useAuth();
  const toast = useToast();
  const [filter, setFilter] = useState("all");
  const { data, error, loading, reload } = useApi<any>(`/gst/reconciliation/${batchId}`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading && !data) return <Skeleton className="h-96" />;
  if (!data) return null;
  const rows = data.records.filter((r: any) => filter === "all" || r.status === filter);
  const review = async (id: string, decision: "accepted" | "rejected") => {
    try { await api(`/gst/reconciliation/records/${id}/review`, { body: { decision } }); toast(decision === "accepted" ? "Match accepted" : "Match rejected", "good"); reload(); }
    catch (e) { toast(errorText(e), "bad"); }
  };
  const opts = [{ value: "all", label: "All" }, ...ORDER.filter((k) => data.summary[k]).map((k) => ({ value: k, label: `${k.replace(/_/g, " ")} (${data.summary[k]})` }))];
  return (
    <div>
      <Link to="/app/gst" className="mb-3 inline-flex items-center gap-1 text-xs text-ink-400 hover:text-ink-200"><ArrowLeft className="size-3.5" />GST</Link>
      <PageHeader title={`GSTR-2B · ${data.period ?? ""}`} sub={`${data.filename} · ${data.row_count} rows`}
        actions={can("gst:write") && <Button size="sm" variant="outline" icon={<RefreshCw className="size-3.5" />} onClick={async () => { await api(`/gst/reconciliation/${batchId}/rerun`, { method: "POST" }); reload(); toast("Reconciliation re-run", "good"); }}>Re-run matching</Button>} />
      <Card className="mb-4"><SummaryBar summary={data.summary} /></Card>
      <div className="mb-3 overflow-x-auto"><Segmented value={filter} options={opts} onChange={setFilter} /></div>
      <Card className="!p-0 overflow-x-auto">
        <table className="w-full min-w-[900px] text-sm">
          <thead className="bg-ink-850/70 text-left text-xs text-ink-400">
            <tr><th className="px-4 py-3 font-normal">Status</th><th className="px-3 font-normal">Supplier</th><th className="px-3 font-normal">Your books</th><th className="px-3 font-normal">GSTR-2B</th><th className="px-3 font-normal">Differences</th><th className="px-4 font-normal">Review</th></tr>
          </thead>
          <tbody>
            {rows.map((r: any) => (
              <tr key={r.id} className="border-t border-ink-750 align-top hover:bg-ink-750/40">
                <td className="px-4 py-3"><StatusBadge s={r.status} />{r.match_score != null && <p className="num mt-1 text-[11px] text-ink-500">score {(r.match_score * 100).toFixed(0)}%</p>}</td>
                <td className="px-3 py-3"><p>{r.gstr2b?.supplier_name ?? r.invoice?.vendor_name ?? "—"}</p><p className="font-mono text-[11px] text-ink-500">{r.gstr2b?.supplier_gstin ?? r.invoice?.vendor_gstin}</p></td>
                <td className="px-3 py-3">{r.invoice ? <Link to={`/app/invoices/${r.invoice.id}`} className="hover:text-cyan"><p className="font-mono text-xs">{r.invoice.invoice_number}</p><p className="text-xs text-ink-400">{fmtDate(r.invoice.invoice_date)} · <span className="num">{inr(r.invoice.total)}</span></p></Link> : <span className="text-xs text-ink-500">Not in books</span>}</td>
                <td className="px-3 py-3">{r.gstr2b ? <><p className="font-mono text-xs">{r.gstr2b.invoice_number}</p><p className="text-xs text-ink-400">{fmtDate(r.gstr2b.invoice_date)} · <span className="num">{inr(r.gstr2b.total)}</span></p></> : <span className="text-xs text-ink-500">Not reported by supplier</span>}</td>
                <td className="px-3 py-3 text-xs">
                  {r.match_details?.differences && Object.keys(r.match_details.differences).length ? Object.entries(r.match_details.differences).map(([k, v]: any) => (
                    <p key={k}><span className="text-ink-400">{k.toUpperCase()}</span> books <span className="num">{inr(v.books)}</span> vs 2B <span className="num">{inr(v.gstr2b)}</span></p>
                  )) : <span className="text-ink-500">{r.match_details?.note ?? r.match_details?.basis ?? "—"}</span>}
                </td>
                <td className="px-4 py-3">
                  {r.review_status !== "pending" ? <Badge t={r.review_status === "accepted" ? "good" : "muted"}>{r.review_status}</Badge> : can("gst:write") && r.invoice && r.gstr2b ? (
                    <div className="flex gap-1">
                      <Button size="sm" variant="outline" aria-label="Accept match" onClick={() => review(r.id, "accepted")}><Check className="size-3.5" /></Button>
                      <Button size="sm" variant="ghost" aria-label="Reject match" onClick={() => review(r.id, "rejected")}><X className="size-3.5" /></Button>
                    </div>
                  ) : <span className="text-xs text-ink-500">—</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
}
