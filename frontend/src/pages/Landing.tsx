import { Link } from "react-router-dom";
import { motion } from "motion/react";
import { ArrowRight, BadgeCheck, Bot, Copy, FileScan, Gauge, Languages, Receipt, ShieldCheck, TrendingUp, Zap } from "lucide-react";
import { Card } from "../components/ui";
import { useAuth } from "../lib/auth";

const FEATURES = [
  { icon: FileScan, title: "Invoice extraction", body: "Reads vendor, GSTIN, line items and tax from PDFs and photos, and marks each field high, medium or low confidence." },
  { icon: BadgeCheck, title: "Deterministic GST checks", body: "Versioned rules check GSTIN check digits, the CGST/SGST or IGST split, line arithmetic and totals. The AI only reads the invoice; the rules decide whether the numbers add up." },
  { icon: Copy, title: "Duplicate detection", body: "Flags a second upload of the same file, the same vendor and invoice number, or a near-identical amount. You decide what happens to it." },
  { icon: Receipt, title: "GSTR-2B reconciliation", body: "Upload your GSTR-2B export and see matched, mismatched and missing invoices before you claim input tax credit." },
  { icon: TrendingUp, title: "Cash-flow forecast", body: "Next three months of purchase outflow with an 80% range, tested against a moving-average baseline. Needs six months of history." },
  { icon: Bot, title: "Assistant in Hindi and Hinglish", body: "Ask \"Is mahine kitna GST pay kiya?\" and get the figure from your own confirmed invoices." },
  { icon: Gauge, title: "Health score", body: "A 0–100 indicator built from payment timing, spend stability, GST matches and review backlog, with the reason for each part." },
  { icon: ShieldCheck, title: "CA client workspaces", body: "A client authorises your firm for read, review or full access and can revoke it. Every action lands in the client's audit history." },
];

export default function Landing() {
  const { user } = useAuth();
  return (
    <div className="relative overflow-hidden">
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-[640px] bg-[radial-gradient(60%_50%_at_70%_0%,rgb(34_211_238/0.14),transparent),radial-gradient(40%_40%_at_10%_10%,rgb(59_130_246/0.12),transparent)]" />
      <header className="relative mx-auto flex max-w-6xl items-center justify-between px-6 py-5">
        <span className="flex items-center gap-2 text-lg font-semibold"><span className="grid size-8 place-items-center rounded-lg bg-cyan/10 ring-1 ring-cyan/30"><Zap className="size-4 text-cyan" /></span>Vyapar<span className="-ml-2 text-cyan">AI</span></span>
        <nav className="flex items-center gap-2">
          {user ? <Link to="/app" className="rounded-lg bg-cyan px-4 py-2 text-sm font-medium text-ink-950">Open dashboard</Link> : (
            <>
              <Link to="/login" className="rounded-lg px-3 py-2 text-sm text-ink-300 hover:text-ink-100">Sign in</Link>
              <Link to="/register" className="rounded-lg bg-cyan px-4 py-2 text-sm font-medium text-ink-950">Get started</Link>
            </>
          )}
        </nav>
      </header>

      <section className="relative mx-auto max-w-6xl px-6 pb-16 pt-14 md:pt-24">
        <motion.p initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className="text-xs font-medium uppercase tracking-[0.18em] text-cyan">
          Financial operations for Indian MSMEs and CA firms
        </motion.p>
        <motion.h1 initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.05 }}
          className="mt-4 max-w-3xl text-4xl font-semibold leading-[1.05] tracking-tight md:text-6xl">
          Purchase invoices read, <span className="bg-gradient-to-r from-cyan to-azure bg-clip-text text-transparent">checked for GST errors</span> and filed in one place.
        </motion.h1>
        <motion.p initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.1 }} className="mt-5 max-w-2xl text-lg text-ink-300">
          Upload purchase invoices. VyaparAI reads them, checks the GST maths, catches duplicates and unusual bills, and answers questions about your actual numbers.
          You review anything uncertain before it counts.
        </motion.p>
        <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: 0.15 }} className="mt-8 flex flex-wrap gap-3">
          <Link to={user ? "/app" : "/register"} className="group inline-flex items-center gap-2 rounded-xl bg-cyan px-5 py-3 text-sm font-semibold text-ink-950 shadow-[0_10px_40px_-10px_rgb(34_211_238/0.7)]">
            Start with your first invoice <ArrowRight className="size-4 transition-transform group-hover:translate-x-0.5" />
          </Link>
          <a href="#how" className="rounded-xl border border-ink-600 px-5 py-3 text-sm text-ink-200 hover:border-ink-500">How it works</a>
        </motion.div>
        <p className="mt-4 flex items-center gap-2 text-xs text-ink-500"><Languages className="size-3.5" /> English · Hinglish · हिन्दी</p>
      </section>

      <section id="how" className="relative mx-auto grid max-w-6xl gap-4 px-6 pb-16 md:grid-cols-4">
        {["Upload PDF or photo", "AI extracts, you confirm", "Rules check GST & duplicates", "Dashboards and answers update"].map((s, i) => (
          <motion.div key={s} initial={{ opacity: 0, y: 12 }} whileInView={{ opacity: 1, y: 0 }} viewport={{ once: true }} transition={{ delay: i * 0.06 }}
            className="rounded-2xl border border-ink-700 bg-ink-850/60 p-5">
            <span className="font-mono text-xs text-cyan">0{i + 1}</span>
            <p className="mt-2 font-medium">{s}</p>
          </motion.div>
        ))}
      </section>

      <section className="relative mx-auto max-w-6xl px-6 pb-24">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {FEATURES.map((f) => (
            <Card key={f.title} interactive className="h-full">
              <f.icon className="size-5 text-cyan" />
              <h3 className="mt-3 font-medium">{f.title}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-ink-400">{f.body}</p>
            </Card>
          ))}
        </div>
        <p className="mt-10 text-center text-xs text-ink-500">
          Reconciliation uses the GSTR-2B file you download from the GST portal. VyaparAI does not connect to the portal yet.
        </p>
      </section>
    </div>
  );
}
