import { useState } from "react";
import { Link } from "react-router-dom";
import { motion } from "motion/react";
import clsx from "clsx";
import { AlertTriangle, ArrowDownRight, ArrowUpRight, Gauge, Radar, ShieldAlert, TrendingUp } from "lucide-react";
import { api, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { compactInr, fmtDate, fmtDateTime, inr, inr0, titleCase, toNum } from "../lib/format";
import { Badge, Button, Callout, Card, CardTitle, EmptyState, ErrorState, PageHeader, Segmented, Skeleton, Stat, StatusBadge, useToast } from "../components/ui";
import { Donut, ForecastChart, PALETTE, SpendBars } from "../components/charts";
import { Ring } from "./Dashboard";

export default function Analytics({ view }: { view: "expenses" | "forecast" | "anomalies" | "health" }) {
  return { expenses: <Expenses />, forecast: <Forecast />, anomalies: <Anomalies />, health: <Health /> }[view];
}

type P = "this_month" | "last_month" | "this_quarter" | "this_year" | "all_time";

function Expenses() {
  const [period, setPeriod] = useState<P>("this_year");
  const { data, error, loading, reload } = useApi<any>(`/analytics/expenses?period=${period}`);
  return (
    <div>
      <PageHeader eyebrow="Analytics" title="Expense analytics" sub="Actual recorded figures from confirmed purchase invoices." />
      <div className="mb-4 overflow-x-auto"><Segmented value={period} onChange={setPeriod} options={[{ value: "this_month", label: "This month" }, { value: "last_month", label: "Last month" },
        { value: "this_quarter", label: "Quarter" }, { value: "this_year", label: "Financial year" }, { value: "all_time", label: "All time" }]} /></div>
      {error ? <ErrorState message={error} onRetry={reload} /> : !data ? <Skeleton className="h-96" /> : (
        <div className={clsx("space-y-4 transition-opacity", loading && "opacity-60")}>
          <div className="grid gap-4 md:grid-cols-4">
            <Card><Stat label={`Purchases · ${data.period}`} value={inr0(data.spend.total)} sub={`${data.spend.count} invoices`} /></Card>
            <Card><Stat label="Taxable value" value={inr0(data.spend.taxable)} /></Card>
            <Card><Stat label="GST on purchases" value={inr0(data.gst.total)} sub={`CGST ${compactInr(data.gst.cgst)} · SGST ${compactInr(data.gst.sgst)} · IGST ${compactInr(data.gst.igst)}`} /></Card>
            <Card><Stat label="Month-to-date vs last month" value={<span className={toNum(data.change.change) > 0 ? "text-warn" : "text-good"}>{toNum(data.change.change) > 0 ? "+" : ""}{inr0(data.change.change)}</span>} sub={data.change.previous_label} /></Card>
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2"><CardTitle sub="Last 12 months">Monthly spending</CardTitle><SpendBars data={data.monthly} height={260} /></Card>
            <Card><CardTitle>By category</CardTitle>
              {data.categories.length ? <>
                <Donut data={data.categories.map((c: any) => ({ name: c.category, value: toNum(c.total) }))} height={180} />
                <ul className="mt-3 space-y-1.5 text-xs">{data.categories.map((c: any, i: number) => (
                  <li key={c.category} className="flex items-center gap-2"><span className="size-2 rounded-full" style={{ background: PALETTE[i % PALETTE.length] }} /><span className="text-ink-300">{c.category}</span><span className="num ml-auto">{inr0(c.total)}</span></li>
                ))}</ul>
              </> : <p className="text-sm text-ink-400">No data for this period.</p>}
            </Card>
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card><CardTitle>Top vendors</CardTitle>
              <table className="w-full text-sm"><tbody>{data.vendors.map((v: any) => (
                <tr key={v.vendor_id ?? v.name} className="border-t border-ink-750 first:border-0"><td className="py-2"><Link to={`/app/vendors/${v.vendor_id}`} className="hover:text-cyan">{v.name}</Link></td><td className="text-xs text-ink-400">{v.count} inv.</td><td className="num text-right">{inr0(v.total)}</td></tr>
              ))}</tbody></table>
            </Card>
            <Card><CardTitle sub={`${data.change.current_label} vs ${data.change.previous_label}`}>What changed</CardTitle>
              {data.change.drivers.length ? <ul className="space-y-2 text-sm">{data.change.drivers.map((d: any) => (
                <li key={d.type + d.name} className="flex items-center gap-2">
                  {toNum(d.change) > 0 ? <ArrowUpRight className="size-4 text-warn" /> : <ArrowDownRight className="size-4 text-good" />}
                  <span className="flex-1">{d.name} <span className="text-xs text-ink-500">({d.type})</span></span><span className="num">{toNum(d.change) > 0 ? "+" : ""}{inr0(d.change)}</span>
                </li>))}</ul> : <p className="text-sm text-ink-400">No change between the periods.</p>}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}

function Forecast() {
  const { data, error, loading, reload } = useApi<any>("/analytics/forecast?horizon=3");
  return (
    <div>
      <PageHeader eyebrow="Analytics" title="Cash-flow forecast" sub="Estimated purchase outflow for the next three months, with an 80% range." />
      {error ? <ErrorState message={error} onRetry={reload} /> : loading || !data ? <Skeleton className="h-96" /> : (
        <div className="space-y-4">
          {data.status !== "ok" && <Callout t="warn">{data.message}</Callout>}
          {data.status === "ok" && (
            <>
              <div className="grid gap-4 md:grid-cols-3">
                {data.forecast.map((f: any, i: number) => (
                  <Card key={f.period} interactive><p className="text-xs text-ink-400">{f.period} <Badge t="warn" className="ml-1">estimate</Badge></p>
                    <p className="num mt-1 text-2xl font-semibold">{inr0(f.predicted_amount)}</p>
                    <p className="num mt-1 text-xs text-ink-400">80% range {compactInr(f.lower_bound)} – {compactInr(f.upper_bound)}{i > 0 && " · wider further out"}</p></Card>
                ))}
              </div>
              <Card><CardTitle sub="Solid: actual confirmed purchases. Dashed: forecast. Band: likely range.">History and forecast</CardTitle><ForecastChart history={data.history} forecast={data.forecast} /></Card>
              <div className="grid gap-4 md:grid-cols-2">
                <Card><CardTitle>Model comparison (rolling backtest)</CardTitle>
                  <table className="w-full text-sm"><thead><tr className="text-left text-xs text-ink-500"><th className="pb-2 font-normal">Method</th><th className="font-normal text-right">MAE</th><th className="font-normal text-right">RMSE</th></tr></thead>
                    <tbody>{(["moving_average", "linear_regression"] as const).map((k) => (
                      <tr key={k} className="border-t border-ink-750"><td className="py-2">{titleCase(k)} {k === "moving_average" && <span className="text-xs text-ink-500">(baseline)</span>} {data.method === k && <Badge t="good">used</Badge>}</td>
                        <td className="num text-right">{inr0(data.metrics[k].mae)}</td><td className="num text-right">{inr0(data.metrics[k].rmse)}</td></tr>))}</tbody></table>
                  <p className="mt-3 text-xs text-ink-400">Backtested on the last {data.metrics.backtest_months} months.</p>
                </Card>
                <Card><CardTitle>How this was calculated</CardTitle><p className="text-sm leading-relaxed text-ink-300">{data.explanation}</p></Card>
              </div>
            </>
          )}
          <Card><CardTitle sub="Due dates on confirmed invoices">Scheduled payables</CardTitle>
            <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
              {Object.entries(data.upcoming_payables).map(([k, v]) => <Stat key={k} label={titleCase(k)} value={inr0(v)} accent={k === "overdue" && toNum(v) > 0} />)}
            </div>
          </Card>
        </div>
      )}
    </div>
  );
}

function Anomalies() {
  const { can } = useAuth();
  const toast = useToast();
  const [status, setStatus] = useState<"open" | "dismissed" | "resolved" | "all">("open");
  const [scanning, setScanning] = useState(false);
  const { data, error, loading, reload } = useApi<any>(`/analytics/anomalies?status=${status}`);
  const scan = async () => {
    setScanning(true);
    try { const r = await api<any>("/analytics/anomalies/scan", { method: "POST" }); toast(r.status === "ok" ? `Scan complete: ${r.alerts} statistical outlier(s)` : r.message, r.status === "ok" ? "good" : "info"); reload(); }
    catch (e) { toast(errorText(e), "bad"); } finally { setScanning(false); }
  };
  const update = async (id: string, s: string) => { try { await api(`/analytics/anomalies/${id}`, { method: "PATCH", body: { status: s } }); reload(); } catch (e) { toast(errorText(e), "bad"); } };
  return (
    <div>
      <PageHeader eyebrow="Analytics" title="Anomaly detection" sub="Business rules on every confirmed invoice, plus an Isolation Forest scan across your history."
        actions={can("invoice:confirm") && <Button icon={<Radar className="size-4" />} loading={scanning} onClick={scan}>Run Isolation Forest scan</Button>} />
      <Callout className="mb-4">An alert means something is unusual compared with your own history. It is a reason to check the documents, not evidence of fraud.</Callout>
      <div className="mb-4"><Segmented value={status} onChange={setStatus} options={[{ value: "open", label: "Open" }, { value: "resolved", label: "Resolved" }, { value: "dismissed", label: "Dismissed" }, { value: "all", label: "All" }]} /></div>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Skeleton className="h-64" /> : !data?.alerts.length ? (
        <Card><EmptyState icon={<ShieldAlert className="size-5" />} title="No alerts">Nothing unusual in this view.</EmptyState></Card>
      ) : (
        <div className="space-y-3">
          {data.alerts.map((a: any, i: number) => (
            <motion.div key={a.id} initial={{ opacity: 0, x: -6 }} animate={{ opacity: 1, x: 0 }} transition={{ delay: i * 0.03 }}>
              <Card>
                <div className="flex flex-wrap items-start gap-4">
                  <div className="relative grid size-12 shrink-0 place-items-center">
                    <svg viewBox="0 0 36 36" className="absolute inset-0"><circle cx="18" cy="18" r="15" stroke="#232932" strokeWidth="3" fill="none" />
                      <circle cx="18" cy="18" r="15" stroke={a.score > 0.7 ? "#fb7185" : a.score > 0.4 ? "#fbbf24" : "#22d3ee"} strokeWidth="3" fill="none" strokeDasharray={`${a.score * 94} 94`} transform="rotate(-90 18 18)" strokeLinecap="round" /></svg>
                    <span className="num text-[11px] font-semibold">{Math.round(a.score * 100)}</span>
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-2"><p className="font-medium">{titleCase(a.kind)}</p><StatusBadge s={a.status} /></div>
                    <p className="mt-1 text-sm text-ink-200">{a.explanation}</p>
                    <p className="mt-1 text-xs text-ink-400"><AlertTriangle className="mr-1 inline size-3" />{a.recommended_action}</p>
                    {a.invoice && <Link to={`/app/invoices/${a.invoice.id}`} className="mt-2 inline-block text-xs text-cyan">{a.invoice.vendor_name} · {a.invoice.invoice_number} · {inr(a.invoice.total)} · {fmtDate(a.invoice.invoice_date)}</Link>}
                  </div>
                  {can("invoice:review") && a.status === "open" && (
                    <div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => update(a.id, "resolved")}>Mark resolved</Button><Button size="sm" variant="ghost" onClick={() => update(a.id, "dismissed")}>Dismiss</Button></div>
                  )}
                </div>
                <p className="mt-2 text-right text-[11px] text-ink-500">{fmtDateTime(a.created_at)}</p>
              </Card>
            </motion.div>
          ))}
        </div>
      )}
    </div>
  );
}

function Health() {
  const { data, error, loading, reload } = useApi<any>("/analytics/health-score");
  return (
    <div>
      <PageHeader eyebrow="Analytics" title="Financial health score" sub="An explainable 0–100 indicator built from four components." />
      {error ? <ErrorState message={error} onRetry={reload} /> : loading || !data ? <Skeleton className="h-96" /> : (
        <div className="space-y-4">
          <Callout t="warn">{data.disclaimer}</Callout>
          <div className="grid gap-4 lg:grid-cols-[320px_1fr]">
            <Card className="flex flex-col items-center justify-center text-center">
              {data.score != null ? <Ring value={data.score} size={180} /> : <Gauge className="size-16 text-ink-500" />}
              <p className="mt-4 text-sm text-ink-300">{data.score != null ? (data.status === "partial" ? `Partial score: ${data.components.filter((c: any) => c.score != null).length} of 4 components have enough data` : "All four components scored") : "Not enough data to score yet"}</p>
              <p className="mt-1 text-xs text-ink-500">Calculated {fmtDateTime(data.calculated_at)}</p>
              {data.method && <p className="mt-3 text-xs text-ink-500">{data.method}</p>}
            </Card>
            <div className="grid gap-4 sm:grid-cols-2">
              {data.components.map((c: any) => (
                <Card key={c.key} interactive>
                  <div className="flex items-center justify-between"><p className="font-medium">{c.label}</p>
                    {c.score != null ? <span className={clsx("num text-xl font-semibold", c.score >= 75 ? "text-good" : c.score >= 50 ? "text-warn" : "text-bad")}>{c.score}</span> : <Badge>no data</Badge>}</div>
                  <div className="mt-2 h-1.5 overflow-hidden rounded-full bg-ink-750"><motion.div className="h-full rounded-full bg-gradient-to-r from-cyan to-azure" initial={{ width: 0 }} animate={{ width: `${c.score ?? 0}%` }} transition={{ duration: 0.9 }} /></div>
                  <p className="mt-3 text-sm text-ink-300">{c.reason}</p>
                  {c.suggestion && <p className="mt-2 flex gap-1.5 text-xs text-cyan"><TrendingUp className="size-3.5 shrink-0" />{c.suggestion}</p>}
                  {c.weight > 0 && <p className="mt-2 text-[11px] text-ink-500">Weight {(c.weight * 100).toFixed(0)}%</p>}
                </Card>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
