import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { motion } from "motion/react";
import { ArrowLeft, Search, ShieldAlert, Store } from "lucide-react";
import { useApi } from "../lib/useApi";
import { compactInr, fmtDate, inr, inr0, pct } from "../lib/format";
import { Badge, Card, CardTitle, EmptyState, ErrorState, PageHeader, Skeleton, Stat, StatusBadge } from "../components/ui";
import { SpendBars } from "../components/charts";

export default function Vendors() {
  const { id } = useParams();
  return id ? <VendorDetail id={id} /> : <VendorList />;
}

function VendorList() {
  const [q, setQ] = useState("");
  const [sort, setSort] = useState("total");
  const { data, error, loading, reload } = useApi<any[]>(`/vendors?sort=${sort}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
  return (
    <div>
      <PageHeader eyebrow="Vendors" title="Vendor management" sub="Vendors are created when you confirm their invoices, keyed by GSTIN." />
      <div className="mb-4 flex flex-wrap gap-2">
        <div className="relative min-w-[240px] flex-1"><Search className="absolute left-3 top-1/2 size-4 -translate-y-1/2 text-ink-500" />
          <input className="field pl-9" placeholder="Search name or GSTIN" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search vendors" maxLength={60} /></div>
        <select className="field !w-auto" value={sort} onChange={(e) => setSort(e.target.value)} aria-label="Sort vendors">
          <option value="total">Highest purchase value</option><option value="outstanding">Highest outstanding</option><option value="count">Most invoices</option><option value="name">Name</option>
        </select>
      </div>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Skeleton className="h-80" /> : !data?.length ? (
        <Card><EmptyState icon={<Store className="size-5" />} title="No vendors yet">Confirm an invoice and its vendor appears here.</EmptyState></Card>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {data.map((v, i) => (
            <motion.div key={v.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.03 }}>
              <Link to={`/app/vendors/${v.id}`}>
                <Card interactive>
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0"><p className="truncate font-medium">{v.name}</p><p className="font-mono text-[11px] text-ink-500">{v.gstin ?? "No GSTIN"}</p></div>
                    {v.category && <Badge>{v.category}</Badge>}
                  </div>
                  <div className="mt-4 grid grid-cols-3 gap-2 text-xs">
                    <div><p className="text-ink-500">Purchases</p><p className="num mt-0.5 text-sm text-ink-100">{compactInr(v.total_purchase)}</p></div>
                    <div><p className="text-ink-500">Invoices</p><p className="num mt-0.5 text-sm text-ink-100">{v.invoice_count}</p></div>
                    <div><p className="text-ink-500">Outstanding</p><p className="num mt-0.5 text-sm text-ink-100">{compactInr(v.outstanding)}</p></div>
                  </div>
                  <div className="mt-3 h-1 overflow-hidden rounded-full bg-ink-750"><motion.div className="h-full bg-cyan" initial={{ width: 0 }} animate={{ width: pct(v.share) }} transition={{ duration: 0.8 }} /></div>
                  <p className="mt-1 text-[11px] text-ink-500">{pct(v.share, 1)} of total purchases</p>
                </Card>
              </Link>
            </motion.div>
          ))}
        </div>
      )}
    </div>
  );
}

function VendorDetail({ id }: { id: string }) {
  const { data: v, error, reload } = useApi<any>(`/vendors/${id}`);
  const { data: m } = useApi<any>(`/vendors/${id}/metrics`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (!v) return <Skeleton className="h-96" />;
  const ph = v.payment_history;
  const insights: string[] = [];
  if (m?.trend?.change_pct != null) insights.push(`Average monthly spend over the last 3 months is ${inr0(m.trend.recent_3_month_avg)}, ${m.trend.change_pct >= 0 ? "up" : "down"} ${Math.abs(m.trend.change_pct).toFixed(0)}% on earlier months.`);
  if (ph.paid_count) insights.push(`${ph.on_time_count} of ${ph.paid_count} paid invoices were paid on time${ph.average_days_late != null ? `; average ${ph.average_days_late > 0 ? `${ph.average_days_late} days late` : `${Math.abs(ph.average_days_late)} days early`}` : ""}.`);
  if (v.known_names?.length > 1) insights.push(`This GSTIN has appeared under ${v.known_names.length} names: ${v.known_names.join(", ")}.`);
  const recon = Object.entries(v.reconciliation ?? {});
  return (
    <div>
      <Link to="/app/vendors" className="mb-3 inline-flex items-center gap-1 text-xs text-ink-400 hover:text-ink-200"><ArrowLeft className="size-3.5" />Vendors</Link>
      <PageHeader eyebrow="Vendor intelligence" title={v.name} sub={<span className="font-mono">{v.gstin ?? "No GSTIN"}</span>}
        actions={v.open_alerts > 0 && <Link to="/app/analytics/anomalies"><Badge t="info"><ShieldAlert className="size-3" />{v.open_alerts} open alert(s)</Badge></Link>} />
      <div className="grid gap-4 md:grid-cols-4">
        <Card><Stat label="Total purchases" value={inr0(v.total_purchase)} /></Card>
        <Card><Stat label="Invoices" value={v.invoice_count} sub={`Last ${fmtDate(v.last_invoice_date)}`} /></Card>
        <Card><Stat label="Average invoice" value={inr0(v.average_invoice)} /></Card>
        <Card><Stat label="Outstanding" value={inr0(v.outstanding)} accent={Number(v.outstanding) > 0} /></Card>
      </div>
      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2"><CardTitle sub="Confirmed invoices by month">Spending trend</CardTitle>
          {m?.monthly?.length ? <SpendBars data={m.monthly.map((x: any) => ({ label: x.period, total: x.total }))} height={220} /> : <p className="text-sm text-ink-400">No confirmed invoices yet.</p>}
        </Card>
        <Card><CardTitle>Insights</CardTitle>
          <ul className="space-y-2 text-sm text-ink-200">{insights.length ? insights.map((t) => <li key={t}>• {t}</li>) : <li className="text-ink-400">More history is needed for insights.</li>}</ul>
          <p className="mt-4 text-xs text-ink-500">Reconciliation: {recon.length ? recon.map(([k, n]) => `${n} ${k.replace(/_/g, " ")}`).join(", ") : "not reconciled yet"}</p>
        </Card>
      </div>
      <Card className="mt-4 !p-0 overflow-x-auto">
        <table className="w-full min-w-[600px] text-sm">
          <thead className="bg-ink-850/70 text-left text-xs text-ink-400"><tr><th className="px-4 py-3 font-normal">Invoice</th><th className="font-normal">Date</th><th className="font-normal">Status</th><th className="font-normal">GST check</th><th className="px-4 text-right font-normal">Total</th></tr></thead>
          <tbody>{v.invoices.map((i: any) => (
            <tr key={i.id} className="border-t border-ink-750 hover:bg-ink-750/40">
              <td className="px-4 py-2.5"><Link to={`/app/invoices/${i.id}`} className="font-mono text-xs hover:text-cyan">{i.invoice_number}</Link></td>
              <td className="text-ink-300">{fmtDate(i.invoice_date)}</td><td><StatusBadge s={i.status} /></td><td><StatusBadge s={i.validation_status} /></td>
              <td className="num px-4 text-right">{inr(i.total)}</td>
            </tr>
          ))}</tbody>
        </table>
      </Card>
    </div>
  );
}
