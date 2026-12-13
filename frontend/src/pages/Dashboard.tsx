import { Link } from "react-router-dom";
import { motion } from "motion/react";
import { ArrowDownRight, ArrowUpRight, Bot, CalendarClock, FileWarning, Sparkles, Upload, Wallet } from "lucide-react";
import clsx from "clsx";
import { useApi } from "../lib/useApi";
import { useAuth } from "../lib/auth";
import { compactInr, fmtDate, inr, inr0, toNum } from "../lib/format";
import { Badge, Button, Card, CardTitle, DemoTag, EmptyState, ErrorState, PageHeader, Skeleton, StatusBadge } from "../components/ui";
import { Donut, PALETTE, Sparkline, SpendBars } from "../components/charts";

const item = { hidden: { opacity: 0, y: 10 }, show: { opacity: 1, y: 0 } };

export default function Dashboard() {
  const { org, can, user } = useAuth();
  const { data: d, error, loading, reload } = useApi<any>("/analytics/dashboard");
  const { data: health } = useApi<any>("/analytics/health-score");
  const { data: fc } = useApi<any>("/analytics/forecast");

  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading || !d) return <DashSkeleton />;

  const cur = toNum(d.spend_this_month.total), prev = toNum(d.spend_last_month.total);
  const delta = prev && cur ? (cur - prev) / prev : null;
  const cats = d.categories.slice(0, 6).map((c: any) => ({ name: c.category, value: toNum(c.total) }));
  const empty = d.recent.length === 0;
  const insights = buildInsights(d, health, fc);

  return (
    <div>
      <PageHeader eyebrow="Overview" title={`Namaste, ${user?.name.split(" ")[0] ?? ""}`}
        sub={<span className="flex flex-wrap items-center gap-2">{org?.name} · {d.period_label}{d.contains_demo_data && <DemoTag />}</span>}
        actions={can("invoice:upload") && <Link to="/app/invoices/upload"><Button icon={<Upload className="size-4" />}>Upload invoices</Button></Link>} />

      {empty && (
        <Card className="mb-5"><EmptyState icon={<Upload className="size-5" />} title="No invoices yet"
          action={can("invoice:upload") && <Link to="/app/invoices/upload"><Button size="sm">Upload your first invoice</Button></Link>}>
          Spending, GST, vendors and forecasts appear here once you confirm invoices.
        </EmptyState></Card>
      )}

      <motion.div variants={{ show: { transition: { staggerChildren: 0.04 } } }} initial="hidden" animate="show" className="grid grid-cols-1 gap-4 md:grid-cols-6 xl:grid-cols-12">
        <motion.div variants={item} className="md:col-span-6 xl:col-span-5">
          <Card interactive className="h-full">
            <CardTitle sub="Confirmed purchase invoices, incl. GST">Spend this month</CardTitle>
            <div className="flex items-end justify-between gap-4">
              <div>
                <p className="num text-4xl font-semibold tracking-tight">{inr0(cur)}</p>
                <p className="mt-1 flex items-center gap-1 text-xs text-ink-400">
                  {delta !== null && (
                    <span className={clsx("inline-flex items-center gap-0.5 font-medium", delta > 0 ? "text-warn" : "text-good")}>
                      {delta > 0 ? <ArrowUpRight className="size-3.5" /> : <ArrowDownRight className="size-3.5" />}{Math.abs(delta * 100).toFixed(0)}%
                    </span>
                  )}
                  {d.spend_this_month.count} invoices so far · last month (full) {inr0(prev)}
                </p>
              </div>
            </div>
            <div className="-mx-1 mt-3"><Sparkline data={d.monthly_trend} height={70} /></div>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-3 xl:col-span-4">
          <Card interactive className="h-full">
            <CardTitle sub="Confirmed invoices minus payments recorded">Outstanding payables</CardTitle>
            <p className="num text-3xl font-semibold">{inr0(d.outstanding.total)}</p>
            <div className="mt-4 grid grid-cols-2 gap-3 text-sm">
              <div className="rounded-xl border border-ink-700 bg-ink-850 p-3"><p className="text-xs text-ink-400">Overdue</p><p className={clsx("num mt-0.5 font-medium", toNum(d.outstanding.overdue) ? "text-bad" : "")}>{inr0(d.outstanding.overdue)}</p></div>
              <div className="rounded-xl border border-ink-700 bg-ink-850 p-3"><p className="text-xs text-ink-400">Unpaid invoices</p><p className="num mt-0.5 font-medium">{d.outstanding.count}</p></div>
            </div>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-3 xl:col-span-3">
          <Card interactive className="h-full">
            <CardTitle>Business cash position</CardTitle>
            {d.cash_position ? (
              <>
                <p className="num text-3xl font-semibold">{inr0(d.cash_position.value)}</p>
                <Badge t="warn" className="mt-2">Estimate</Badge>
                <p className="mt-2 text-xs leading-relaxed text-ink-400">{d.cash_position.basis}</p>
              </>
            ) : (
              <div className="text-sm text-ink-400"><Wallet className="mb-2 size-5" />Not enough reliable data. Add an opening cash balance in <Link className="text-cyan" to="/app/settings">Settings</Link> to see an estimate.</div>
            )}
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-6 xl:col-span-8">
          <Card className="h-full">
            <CardTitle sub="Last 12 months · actual recorded figures" action={<Link to="/app/analytics" className="text-xs text-cyan">Expense analytics →</Link>}>Monthly spending</CardTitle>
            <SpendBars data={d.monthly_trend} />
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-6 xl:col-span-4">
          <Card className="h-full">
            <CardTitle sub="This financial year">Expense categories</CardTitle>
            {cats.length ? (
              <div className="grid grid-cols-[140px_1fr] items-center gap-3">
                <Donut data={cats} height={140} />
                <ul className="space-y-1.5 text-xs">
                  {cats.map((c: any, i: number) => (
                    <li key={c.name} className="flex items-center gap-2"><span className="size-2 shrink-0 rounded-full" style={{ background: PALETTE[i] }} />
                      <span className="truncate text-ink-300">{c.name}</span><span className="num ml-auto whitespace-nowrap text-ink-200">{compactInr(c.value)}</span></li>
                  ))}
                </ul>
              </div>
            ) : <p className="text-sm text-ink-400">No confirmed invoices this year.</p>}
            <p className="mt-3 text-[11px] text-ink-500">{d.income_note}</p>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-6 xl:col-span-4">
          <Card className="h-full">
            <CardTitle action={<Link to="/app/invoices?status=needs_review" className="text-xs text-cyan">View all</Link>}>Invoice review queue</CardTitle>
            <div className="mb-3 flex gap-2 text-xs">
              <Badge t="warn">{d.attention.needs_review} to review</Badge>
              {d.attention.failed > 0 && <Badge t="bad">{d.attention.failed} failed</Badge>}
              {d.attention.possible_duplicates > 0 && <Badge t="warn">{d.attention.possible_duplicates} possible duplicates</Badge>}
            </div>
            <ul className="space-y-1">
              {d.attention.queue.length === 0 && <li className="py-6 text-center text-sm text-ink-400">Nothing waiting for review.</li>}
              {d.attention.queue.slice(0, 5).map((q: any) => (
                <li key={q.id}>
                  <Link to={`/app/invoices/${q.id}`} className="group flex items-center gap-3 rounded-lg px-2 py-2 hover:bg-ink-750">
                    <FileWarning className={clsx("size-4 shrink-0", q.status === "failed" ? "text-bad" : "text-warn")} />
                    <span className="min-w-0 flex-1"><span className="block truncate text-sm">{q.vendor ?? "Unreadable invoice"}</span>
                      <span className="block truncate text-[11px] text-ink-500">{q.message}</span></span>
                    <span className="num text-sm text-ink-300">{inr0(q.total)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-3 xl:col-span-4">
          <Card className="h-full">
            <CardTitle sub="Next 30 days">Upcoming payables</CardTitle>
            <ul className="space-y-1">
              {d.upcoming.length === 0 && <li className="py-6 text-center text-sm text-ink-400">No payments due.</li>}
              {d.upcoming.map((u: any) => (
                <li key={u.invoice_id}>
                  <Link to={`/app/invoices/${u.invoice_id}`} className="flex items-center gap-3 rounded-lg px-2 py-2 hover:bg-ink-750">
                    <CalendarClock className={clsx("size-4 shrink-0", u.overdue ? "text-bad" : "text-ink-400")} />
                    <span className="min-w-0 flex-1"><span className="block truncate text-sm">{u.vendor}</span>
                      <span className={clsx("block text-[11px]", u.overdue ? "text-bad" : "text-ink-500")}>{u.overdue ? "Overdue · " : "Due "}{fmtDate(u.due_date)}</span></span>
                    <span className="num text-sm">{inr0(u.amount_due)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-3 xl:col-span-4">
          <Card className="h-full">
            <CardTitle sub="By purchase value, this financial year" action={<Link to="/app/vendors" className="text-xs text-cyan">Vendors →</Link>}>Top vendors</CardTitle>
            <ul className="space-y-2.5">
              {d.top_vendors.length === 0 && <li className="py-6 text-center text-sm text-ink-400">No vendors yet.</li>}
              {d.top_vendors.map((v: any, i: number) => {
                const max = toNum(d.top_vendors[0].total);
                return (
                  <li key={v.vendor_id ?? i}>
                    <Link to={v.vendor_id ? `/app/vendors/${v.vendor_id}` : "/app/vendors"} className="block">
                      <div className="flex justify-between text-sm"><span className="truncate">{v.name}</span><span className="num text-ink-300">{compactInr(v.total)}</span></div>
                      <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-ink-750">
                        <motion.div initial={{ width: 0 }} animate={{ width: `${(toNum(v.total) / max) * 100}%` }} transition={{ duration: 0.8, delay: i * 0.05 }} className="h-full rounded-full bg-gradient-to-r from-cyan to-azure" />
                      </div>
                    </Link>
                  </li>
                );
              })}
            </ul>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-2 xl:col-span-3">
          <Card interactive className="h-full">
            <CardTitle action={<Link to="/app/gst" className="text-xs text-cyan">Open</Link>}>GST status</CardTitle>
            <p className="text-xs text-ink-400">GST on purchases this month</p>
            <p className="num mt-0.5 text-2xl font-semibold">{inr0(d.gst_this_month.total)}</p>
            <div className="mt-3 flex flex-wrap gap-1.5">
              {Object.entries(d.gst_status.validation).map(([k, v]) => <Badge key={k} t={k === "validated" ? "good" : k === "failed" ? "bad" : "warn"}>{v as number} {k.replace("_", " ")}</Badge>)}
            </div>
            <p className="mt-3 text-xs text-ink-400">
              {Object.keys(d.gst_status.reconciliation).length ? `Reconciliation: ${Object.entries(d.gst_status.reconciliation).map(([k, v]) => `${v} ${k.replace(/_/g, " ")}`).join(", ")}` : "No GSTR-2B imported yet."}
            </p>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-2 xl:col-span-3">
          <Card interactive className="h-full">
            <CardTitle action={<Link to="/app/analytics/health" className="text-xs text-cyan">Details</Link>}>Financial health</CardTitle>
            {health?.score != null ? (
              <div className="flex items-center gap-4"><Ring value={health.score} /><p className="text-xs text-ink-400">{health.status === "partial" ? "Some components need more data. " : ""}Informational only, see Details for the reasons.</p></div>
            ) : <p className="text-sm text-ink-400">Not enough history yet to score.</p>}
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-2 xl:col-span-3">
          <Card interactive className="h-full">
            <CardTitle action={<Link to="/app/analytics/forecast" className="text-xs text-cyan">Forecast</Link>}>Cash-flow forecast</CardTitle>
            {fc?.status === "ok" ? (
              <>
                <p className="text-xs text-ink-400">Expected outflow {fc.forecast[0].period}</p>
                <p className="num mt-0.5 text-2xl font-semibold">{inr0(fc.forecast[0].predicted_amount)}</p>
                <p className="num mt-1 text-xs text-ink-400">Range {compactInr(fc.forecast[0].lower_bound)} – {compactInr(fc.forecast[0].upper_bound)}</p>
                <Badge t="warn" className="mt-2">Estimate</Badge>
              </>
            ) : <p className="text-sm text-ink-400">{fc?.message ?? "Loading…"}</p>}
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-6 xl:col-span-3">
          <Card className="h-full border-cyan/20">
            <CardTitle sub="Calculated from your records" action={<Link to="/app/assistant" aria-label="Ask the assistant"><Bot className="size-4 text-cyan" /></Link>}>Insights</CardTitle>
            <ul className="space-y-2.5 text-[13px] leading-relaxed text-ink-200">
              {insights.map((t, i) => <li key={i} className="flex gap-2"><Sparkles className="mt-0.5 size-3.5 shrink-0 text-cyan" />{t}</li>)}
            </ul>
          </Card>
        </motion.div>

        <motion.div variants={item} className="md:col-span-6 xl:col-span-12">
          <Card>
            <CardTitle action={<Link to="/app/invoices" className="text-xs text-cyan">Invoice history →</Link>}>Recent transactions</CardTitle>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[640px] text-sm">
                <thead><tr className="text-left text-xs text-ink-500"><th className="pb-2 font-normal">Vendor</th><th className="pb-2 font-normal">Invoice</th><th className="pb-2 font-normal">Date</th><th className="pb-2 font-normal">Category</th><th className="pb-2 font-normal">Status</th><th className="pb-2 text-right font-normal">Amount</th></tr></thead>
                <tbody>
                  {d.recent.map((r: any) => (
                    <tr key={r.id} className="group border-t border-ink-750 transition-colors hover:bg-ink-750/60">
                      <td className="py-2.5"><Link to={`/app/invoices/${r.id}`} className="group-hover:text-cyan">{r.vendor ?? "—"}</Link></td>
                      <td className="font-mono text-xs text-ink-300">{r.invoice_number ?? "—"}</td>
                      <td className="text-ink-300">{fmtDate(r.date)}</td>
                      <td className="text-ink-400">{r.category ?? "—"}</td>
                      <td><StatusBadge s={r.status} /></td>
                      <td className="num text-right">{inr(r.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </motion.div>
      </motion.div>
    </div>
  );
}

function buildInsights(d: any, _health: any, fc: any): string[] {
  const out: string[] = [];
  const cur = toNum(d.spend_this_month.total), prev = toNum(d.spend_last_month.total);
  if (prev && cur) out.push(`Month-to-date spend is ${inr0(cur)}, ${cur > prev ? "already above" : "currently below"} last month's full-month total of ${inr0(prev)}.`);
  if (toNum(d.outstanding.overdue) > 0) out.push(`${inr0(d.outstanding.overdue)} of payables is past its due date.`);
  if (d.attention.needs_review) out.push(`${d.attention.needs_review} invoice(s) are not counted in totals until you review and confirm them.`);
  if (d.attention.open_anomalies) out.push(`${d.attention.open_anomalies} unusual-activity alert(s) are open on the Anomalies page.`);
  if (d.top_vendors[0]) out.push(`${d.top_vendors[0].name} is your largest vendor this financial year (${compactInr(d.top_vendors[0].total)}).`);
  if (fc?.status === "ok") out.push(`Next month's purchases are estimated at ${compactInr(fc.forecast[0].predicted_amount)} (range ${compactInr(fc.forecast[0].lower_bound)}–${compactInr(fc.forecast[0].upper_bound)}).`);
  if (!out.length) out.push("Upload and confirm invoices to see insights based on your records.");
  return out.slice(0, 4);
}

export function Ring({ value, size = 76 }: { value: number; size?: number }) {
  const r = size / 2 - 6, c = 2 * Math.PI * r;
  const color = value >= 75 ? "#34d399" : value >= 50 ? "#fbbf24" : "#fb7185";
  return (
    <svg className="shrink-0" width={size} height={size} viewBox={`0 0 ${size} ${size}`} role="img" aria-label={`Score ${value} of 100`}>
      <circle cx={size / 2} cy={size / 2} r={r} stroke="#232932" strokeWidth={7} fill="none" />
      <motion.circle cx={size / 2} cy={size / 2} r={r} stroke={color} strokeWidth={7} fill="none" strokeLinecap="round" transform={`rotate(-90 ${size / 2} ${size / 2})`}
        strokeDasharray={c} initial={{ strokeDashoffset: c }} animate={{ strokeDashoffset: c * (1 - value / 100) }} transition={{ duration: 1.1, ease: "easeOut" }} />
      <text x="50%" y="52%" dominantBaseline="middle" textAnchor="middle" className="fill-ink-100 text-lg font-semibold" style={{ fontSize: size / 4 }}>{value}</text>
    </svg>
  );
}

function DashSkeleton() {
  return (
    <div className="grid grid-cols-1 gap-4 md:grid-cols-6 xl:grid-cols-12">
      <Skeleton className="h-10 md:col-span-6 xl:col-span-12" />
      {["xl:col-span-5", "xl:col-span-4", "xl:col-span-3", "xl:col-span-8", "xl:col-span-4", "xl:col-span-4"].map((s, i) => <Skeleton key={i} className={`h-48 md:col-span-3 ${s}`} />)}
    </div>
  );
}
