import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { motion } from "motion/react";
import { ArrowDown, ArrowUp, Copy, Download, FileText, Search, ShieldAlert, Upload } from "lucide-react";
import { downloadFile, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { fmtDate, inr } from "../lib/format";
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, Skeleton, StatusBadge, useToast } from "../components/ui";

const STATUSES = ["", "needs_review", "confirmed", "processing", "failed", "rejected"];

export default function InvoiceList() {
  const { can } = useAuth();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const [q, setQ] = useState(params.get("q") ?? "");
  const status = params.get("status") ?? "";
  const vstatus = params.get("validation_status") ?? "";
  const sort = params.get("sort") ?? "created";
  const order = params.get("order") ?? "desc";
  const page = Number(params.get("page") ?? 1);
  const dateFrom = params.get("date_from") ?? "";
  const dateTo = params.get("date_to") ?? "";

  const set = (k: string, v: string) => { const p = new URLSearchParams(params); v ? p.set(k, v) : p.delete(k); if (k !== "page") p.delete("page"); setParams(p, { replace: true }); };
  useEffect(() => { const t = setTimeout(() => q !== (params.get("q") ?? "") && set("q", q), 300); return () => clearTimeout(t); }); // debounce search

  const qs = new URLSearchParams({ sort, order, page: String(page), page_size: "20" });
  if (status) qs.set("status", status);
  if (vstatus) qs.set("validation_status", vstatus);
  if (params.get("q")) qs.set("q", params.get("q")!);
  if (dateFrom) qs.set("date_from", dateFrom);
  if (dateTo) qs.set("date_to", dateTo);
  const { data, error, loading, reload } = useApi<any>(`/invoices?${qs}`);
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;

  const exportAs = async (fmt: "csv" | "xlsx" | "tally") => {
    const e = new URLSearchParams({ format: fmt });
    if (status) e.set("status", status);
    if (dateFrom) e.set("date_from", dateFrom);
    if (dateTo) e.set("date_to", dateTo);
    if (params.get("q")) e.set("q", params.get("q")!);
    try { await downloadFile(`/invoices/export?${e}`, fmt === "tally" ? "tally-purchases.xml" : `invoices.${fmt}`); if (fmt === "tally") toast("Tally XML downloaded: confirmed invoices only. In Tally: Gateway › Import › Transactions.", "info"); } catch (err) { toast(errorText(err), "bad"); }
  };
  const SortBtn = ({ k, children }: { k: string; children: string }) => (
    <button onClick={() => { if (sort === k) set("order", order === "desc" ? "asc" : "desc"); else { const p = new URLSearchParams(params); p.set("sort", k); p.set("order", "desc"); setParams(p); } }}
      className="inline-flex items-center gap-1 hover:text-ink-200">{children}{sort === k && (order === "desc" ? <ArrowDown className="size-3" /> : <ArrowUp className="size-3" />)}</button>
  );

  return (
    <div>
      <PageHeader eyebrow="Invoices" title="Invoice history" sub={data ? `${data.total} invoice(s)` : " "}
        actions={<>
          {can("export") && <><Button variant="outline" size="sm" icon={<Download className="size-3.5" />} onClick={() => exportAs("csv")}>CSV</Button>
            <Button variant="outline" size="sm" icon={<Download className="size-3.5" />} onClick={() => exportAs("xlsx")}>Excel</Button>
            <Button variant="outline" size="sm" icon={<Download className="size-3.5" />} onClick={() => exportAs("tally")}>Tally XML</Button></>}
          {can("invoice:upload") && <Link to="/app/invoices/upload"><Button size="sm" icon={<Upload className="size-3.5" />}>Upload</Button></Link>}
        </>} />
      <Card className="mb-4 !p-3">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative min-w-[220px] flex-1">
            <Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-500" />
            <input className="field pl-9" placeholder="Search vendor, GSTIN or invoice number" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search invoices" maxLength={60} />
          </div>
          <select className="field !w-auto" value={status} onChange={(e) => set("status", e.target.value)} aria-label="Status">
            {STATUSES.map((s) => <option key={s} value={s}>{s ? s.replace("_", " ") : "All statuses"}</option>)}
          </select>
          <select className="field !w-auto" value={vstatus} onChange={(e) => set("validation_status", e.target.value)} aria-label="GST validation">
            <option value="">Any GST validation</option><option value="validated">Validated</option><option value="warning">Warning</option><option value="failed">Failed</option><option value="needs_review">Needs review</option>
          </select>
          <input type="date" className="field !w-auto" value={dateFrom} onChange={(e) => set("date_from", e.target.value)} aria-label="From date" />
          <input type="date" className="field !w-auto" value={dateTo} onChange={(e) => set("date_to", e.target.value)} aria-label="To date" />
        </div>
      </Card>
      {error ? <ErrorState message={error} onRetry={reload} /> : (
        <Card className="!p-0 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[860px] text-sm">
              <thead className="bg-ink-850/70 text-left text-xs text-ink-400">
                <tr>
                  <th className="px-4 py-3 font-normal"><SortBtn k="vendor">Vendor</SortBtn></th><th className="px-3 font-normal">Invoice no.</th>
                  <th className="px-3 font-normal"><SortBtn k="date">Date</SortBtn></th><th className="px-3 font-normal">Status</th><th className="px-3 font-normal">GST check</th>
                  <th className="px-3 font-normal">Flags</th><th className="px-4 text-right font-normal"><SortBtn k="total">Total</SortBtn></th>
                </tr>
              </thead>
              <tbody>
                {loading && !data && Array.from({ length: 6 }).map((_, i) => <tr key={i}><td colSpan={7} className="px-4 py-2"><Skeleton className="h-8" /></td></tr>)}
                {data?.items.map((r: any, i: number) => (
                  <motion.tr key={r.id} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ delay: i * 0.015 }} className="group border-t border-ink-750 hover:bg-ink-750/50">
                    <td className="px-4 py-3">
                      <Link to={`/app/invoices/${r.id}`} className="font-medium group-hover:text-cyan">{r.vendor_name ?? <span className="text-ink-500">Not extracted yet</span>}</Link>
                      <p className="font-mono text-[11px] text-ink-500">{r.vendor_gstin ?? ""}</p>
                    </td>
                    <td className="px-3 font-mono text-xs text-ink-300">{r.invoice_number ?? "—"}</td>
                    <td className="px-3 text-ink-300">{fmtDate(r.invoice_date)}</td>
                    <td className="px-3"><StatusBadge s={r.status} /></td>
                    <td className="px-3"><StatusBadge s={r.validation_status} /></td>
                    <td className="px-3"><span className="flex gap-1">
                      {r.has_duplicates && <Badge t="warn"><Copy className="size-3" />Duplicate?</Badge>}
                      {r.open_anomalies > 0 && <Badge t="info"><ShieldAlert className="size-3" />{r.open_anomalies}</Badge>}
                      {r.is_demo && <Badge t="blue">demo</Badge>}
                    </span></td>
                    <td className="num px-4 text-right">{inr(r.total)}</td>
                  </motion.tr>
                ))}
              </tbody>
            </table>
          </div>
          {data && data.items.length === 0 && <EmptyState icon={<FileText className="size-5" />} title="No invoices match">Try clearing filters or upload new invoices.</EmptyState>}
          {data && pages > 1 && (
            <div className="flex items-center justify-between border-t border-ink-750 px-4 py-3 text-xs text-ink-400">
              <span>Page {page} of {pages}</span>
              <div className="flex gap-2">
                <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => set("page", String(page - 1))}>Previous</Button>
                <Button size="sm" variant="outline" disabled={page >= pages} onClick={() => set("page", String(page + 1))}>Next</Button>
              </div>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
