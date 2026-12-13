import { useState } from "react";
import { Link } from "react-router-dom";
import { motion } from "motion/react";
import clsx from "clsx";
import { ArrowUpRight, Receipt } from "lucide-react";
import { useApi } from "../lib/useApi";
import { fmtDate, inr } from "../lib/format";
import { Badge, Button, Card, EmptyState, ErrorState, PageHeader, Segmented, Skeleton, StatusBadge } from "../components/ui";

type F = "all" | "pending" | "partial" | "paid" | "overdue";

export default function Transactions() {
  const [status, setStatus] = useState<F>("all");
  const [page, setPage] = useState(1);
  const [hover, setHover] = useState<string | null>(null);
  const { data, error, loading, reload } = useApi<any>(`/analytics/transactions?status=${status}&page=${page}&page_size=25`);
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  return (
    <div>
      <PageHeader eyebrow="Transactions" title="Payables ledger" sub="Each confirmed purchase invoice and the payments recorded against it." />
      <div className="mb-4"><Segmented value={status} onChange={(v) => { setStatus(v); setPage(1); }}
        options={[{ value: "all", label: "All" }, { value: "pending", label: "Unpaid" }, { value: "overdue", label: "Overdue" }, { value: "partial", label: "Partly paid" }, { value: "paid", label: "Paid" }]} /></div>
      {error ? <ErrorState message={error} onRetry={reload} /> : (
        <Card className="!p-0 overflow-hidden">
          {loading && !data && <div className="space-y-2 p-4">{Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-10" />)}</div>}
          {data?.items.length === 0 && <EmptyState icon={<Receipt className="size-5" />} title="No transactions">Confirmed invoices appear here as payables.</EmptyState>}
          <ul>
            {data?.items.map((t: any) => (
              <motion.li key={t.invoice_id} layout onMouseEnter={() => setHover(t.invoice_id)} onMouseLeave={() => setHover(null)}
                className="relative border-t border-ink-750 first:border-t-0">
                <Link to={`/app/invoices/${t.invoice_id}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 transition-colors hover:bg-ink-750/50">
                  <span className={clsx("grid size-9 shrink-0 place-items-center rounded-xl border", t.overdue ? "border-bad/30 bg-bad/10 text-bad" : t.status === "paid" ? "border-good/25 bg-good/10 text-good" : "border-ink-600 bg-ink-850 text-ink-300")}>
                    <ArrowUpRight className="size-4" />
                  </span>
                  <span className="min-w-[180px] flex-1">
                    <span className="block font-medium">{t.vendor_name}</span>
                    <span className="block text-xs text-ink-500"><span className="font-mono">{t.invoice_number}</span> · {t.category ?? "Uncategorised"} {t.is_demo && <Badge t="blue" className="ml-1">demo</Badge>}</span>
                  </span>
                  <span className="w-32 text-xs text-ink-400">{t.status === "paid" ? `Paid ${fmtDate(t.paid_date)}` : <span className={t.overdue ? "text-bad" : ""}>{t.overdue ? "Overdue since " : "Due "}{fmtDate(t.due_date)}</span>}</span>
                  <StatusBadge s={t.overdue ? "failed" : t.status} />
                  <span className="num w-32 text-right font-medium">{inr(t.amount)}</span>
                </Link>
                {/* Contextual hover detail (also visible on the invoice page for touch/keyboard users) */}
                <motion.div initial={false} animate={{ height: hover === t.invoice_id ? "auto" : 0, opacity: hover === t.invoice_id ? 1 : 0 }} className="overflow-hidden">
                  <div className="flex flex-wrap gap-6 bg-ink-850/60 px-4 py-2 pl-[68px] text-xs text-ink-400">
                    <span>Invoice date {fmtDate(t.invoice_date)}</span><span>Paid <span className="num text-ink-200">{inr(t.amount_paid)}</span></span>
                    <span>Outstanding <span className="num text-ink-200">{inr(t.outstanding)}</span></span>{t.reference && <span>Ref {t.reference}</span>}
                  </div>
                </motion.div>
              </motion.li>
            ))}
          </ul>
          {pages > 1 && (
            <div className="flex items-center justify-between border-t border-ink-750 px-4 py-3 text-xs text-ink-400">
              <span>Page {page} of {pages}</span>
              <div className="flex gap-2"><Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button><Button size="sm" variant="outline" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button></div>
            </div>
          )}
        </Card>
      )}
    </div>
  );
}
