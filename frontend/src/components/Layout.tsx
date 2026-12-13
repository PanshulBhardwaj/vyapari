import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import { AnimatePresence, motion, useReducedMotion } from "motion/react";
import clsx from "clsx";
import {
  Activity, AlertTriangle, BarChart3, Bell, Bot, Briefcase, Building2, ChevronDown, FileText, Gauge, LayoutDashboard, LogOut, Menu,
  Receipt, ScrollText, Settings, ShieldCheck, Sparkles, Store, TrendingUp, Upload, User, X, Zap,
} from "lucide-react";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { inr0, relTime } from "../lib/format";
import { Badge, StatusBadge } from "./ui";

type NavItem = { to: string; label: string; icon: any; perm?: string; children?: { to: string; label: string; icon: any }[] };
const NAV: NavItem[] = [
  { to: "/app", label: "Overview", icon: LayoutDashboard },
  { to: "/app/invoices", label: "Invoices", icon: FileText, perm: "invoice:read" },
  { to: "/app/gst", label: "GST & Reconciliation", icon: Receipt, perm: "gst:read" },
  { to: "/app/transactions", label: "Transactions", icon: Activity, perm: "invoice:read" },
  { to: "/app/vendors", label: "Vendors", icon: Store, perm: "vendor:read" },
  {
    to: "/app/analytics", label: "Analytics", icon: BarChart3, perm: "analytics:read",
    children: [
      { to: "/app/analytics/forecast", label: "Cash-flow forecast", icon: TrendingUp },
      { to: "/app/analytics/anomalies", label: "Anomalies", icon: AlertTriangle },
      { to: "/app/analytics/health", label: "Health score", icon: Gauge },
    ],
  },
  { to: "/app/assistant", label: "AI Assistant", icon: Bot, perm: "assistant:use" },
  { to: "/app/settings", label: "Settings", icon: Settings },
];

function OrgSwitcher() {
  const { orgs, org, selectOrg } = useAuth();
  const [open, setOpen] = useState(false);
  const nav = useNavigate();
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const h = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);
  return (
    <div ref={ref} className="relative">
      <button onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="listbox"
        className="flex w-full items-center gap-2.5 rounded-xl border border-ink-700 bg-ink-850 px-2.5 py-2 text-left hover:border-ink-600">
        <span className="grid size-8 shrink-0 place-items-center rounded-lg bg-gradient-to-br from-cyan/25 to-azure/20 text-xs font-semibold text-cyan">
          {org?.name?.slice(0, 2).toUpperCase() ?? "—"}
        </span>
        <span className="min-w-0 flex-1">
          <span className="block truncate text-[13px] font-medium">{org?.name ?? "No organisation"}</span>
          <span className="block truncate text-[11px] text-ink-400">{org?.access === "ca_client" ? "Client via CA access" : org?.role?.replace(/_/g, " ")}</span>
        </span>
        <ChevronDown className={clsx("size-4 text-ink-400 transition-transform", open && "rotate-180")} />
      </button>
      <AnimatePresence>
        {open && (
          <motion.ul role="listbox" initial={{ opacity: 0, y: -6, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -6, scale: 0.98 }}
            transition={{ duration: 0.16 }} className="absolute left-0 right-0 top-full z-40 mt-2 max-h-80 overflow-auto rounded-xl border border-ink-700 bg-ink-800 p-1 shadow-2xl scrollbar-thin">
            {orgs.map((o) => (
              <li key={o.id}>
                <button role="option" aria-selected={o.id === org?.id} onClick={() => { selectOrg(o.id); setOpen(false); nav("/app"); }}
                  className={clsx("flex w-full items-center justify-between gap-2 rounded-lg px-2.5 py-2 text-left text-[13px] hover:bg-ink-750", o.id === org?.id && "bg-ink-750")}>
                  <span className="truncate">{o.name}</span>
                  {o.access === "ca_client" ? <Badge t="blue">client</Badge> : o.business_type === "ca_firm" ? <Badge t="info">CA firm</Badge> : null}
                </button>
              </li>
            ))}
            <li className="mt-1 border-t border-ink-700 pt-1">
              <button onClick={() => { setOpen(false); nav("/onboarding"); }} className="w-full rounded-lg px-2.5 py-2 text-left text-[13px] text-cyan hover:bg-ink-750">+ New organisation</button>
            </li>
          </motion.ul>
        )}
      </AnimatePresence>
    </div>
  );
}

function Sidebar({ onNavigate }: { onNavigate?: () => void }) {
  const { can, orgs, org } = useAuth();
  const loc = useLocation();
  const showCA = org?.business_type === "ca_firm" || orgs.some((o) => o.access === "ca_client");
  return (
    <div className="flex h-full flex-col gap-5 bg-ink-950 px-3 py-4">
      <Link to="/app" className="flex items-center gap-2 px-2" onClick={onNavigate}>
        <span className="grid size-8 place-items-center rounded-lg bg-cyan/10 ring-1 ring-cyan/30"><Zap className="size-4 text-cyan" /></span>
        <span className="text-[17px] font-semibold tracking-tight">Vyapar<span className="text-cyan">AI</span></span>
      </Link>
      <OrgSwitcher />
      <nav aria-label="Main" className="flex-1 space-y-0.5 overflow-y-auto scrollbar-thin">
        {showCA && <NavRow to="/app/clients" label="Client workspaces" icon={Briefcase} onNavigate={onNavigate} />}
        {NAV.filter((n) => !n.perm || can(n.perm)).map((n) => (
          <div key={n.to}>
            <NavRow {...n} end={n.to === "/app"} onNavigate={onNavigate} />
            {n.children && loc.pathname.startsWith(n.to) && (
              <div className="ml-6 mt-0.5 space-y-0.5 border-l border-ink-700 pl-2">
                {n.children.map((c) => <NavRow key={c.to} {...c} small onNavigate={onNavigate} />)}
              </div>
            )}
          </div>
        ))}
        {can("audit:read") && <NavRow to="/app/audit" label="Audit history" icon={ScrollText} onNavigate={onNavigate} />}
      </nav>
      <NavRow to="/app/profile" label="Profile & security" icon={ShieldCheck} onNavigate={onNavigate} />
    </div>
  );
}

function NavRow({ to, label, icon: Icon, end, small, onNavigate }: { to: string; label: string; icon: any; end?: boolean; small?: boolean; onNavigate?: () => void }) {
  return (
    <NavLink to={to} end={end ?? (to === "/app/analytics")} onClick={onNavigate}
      className={({ isActive }) => clsx("group relative flex items-center gap-2.5 rounded-lg px-2.5 transition-colors", small ? "py-1.5 text-[12.5px]" : "py-2 text-[13.5px]",
        isActive ? "text-ink-100" : "text-ink-400 hover:bg-ink-850 hover:text-ink-200")}>
      {({ isActive }) => (
        <>
          {isActive && <motion.span layoutId={small ? "nav-sub" : "nav-active"} className="absolute inset-0 rounded-lg bg-ink-800 ring-1 ring-ink-700" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
          {isActive && !small && <span className="absolute left-0 top-1/2 h-4 w-0.5 -translate-y-1/2 rounded-full bg-cyan" />}
          <Icon className={clsx("relative size-4 shrink-0", isActive && "text-cyan")} />
          <span className="relative truncate">{label}</span>
        </>
      )}
    </NavLink>
  );
}

/** Right-edge contextual panel: what needs attention. */
function AttentionPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { can } = useAuth();
  const { data } = useApi<any>(open && can("analytics:read") ? "/analytics/dashboard" : null, [open]);
  const a = data?.attention;
  return (
    <EdgePanel side="right" open={open} onClose={onClose} title="Needs attention">
      {!a ? <p className="text-sm text-ink-400">Loading…</p> : (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-2">
            {[["Waiting for review", a.needs_review, "warn"], ["Failed processing", a.failed, "bad"], ["Possible duplicates", a.possible_duplicates, "warn"], ["Open anomaly alerts", a.open_anomalies, "info"]].map(([l, v, t]) => (
              <div key={l as string} className="rounded-xl border border-ink-700 bg-ink-850 p-3">
                <p className={clsx("num text-xl font-semibold", Number(v) ? (t === "bad" ? "text-bad" : t === "warn" ? "text-warn" : "text-cyan") : "text-ink-300")}>{v as number}</p>
                <p className="text-[11px] text-ink-400">{l as string}</p>
              </div>
            ))}
          </div>
          <div className="space-y-1.5">
            {a.queue.length === 0 && <p className="text-sm text-ink-400">Review queue is clear.</p>}
            {a.queue.map((q: any) => (
              <Link key={q.id} to={`/app/invoices/${q.id}`} onClick={onClose} className="block rounded-xl border border-ink-700 bg-ink-850 p-3 hover:border-ink-600">
                <div className="flex items-center justify-between gap-2"><span className="truncate text-sm">{q.vendor ?? "Unknown vendor"}</span><StatusBadge s={q.status} /></div>
                <div className="mt-1 flex justify-between text-xs text-ink-400"><span>{q.invoice_number ?? "No number yet"}</span><span className="num">{inr0(q.total)}</span></div>
                {q.message && <p className="mt-1 text-[11px] text-ink-500">{q.message}</p>}
              </Link>
            ))}
          </div>
          <Link to="/app/analytics/anomalies" onClick={onClose} className="block text-center text-xs text-cyan hover:underline">View anomaly alerts →</Link>
        </div>
      )}
    </EdgePanel>
  );
}

/** Left-edge contextual panel: quick actions + recent uploads. */
function QuickPanel({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { can } = useAuth();
  const { data } = useApi<any>(open && can("invoice:read") ? "/invoices?page_size=6" : null, [open]);
  return (
    <EdgePanel side="left" open={open} onClose={onClose} title="Quick actions">
      <div className="grid gap-2">
        {can("invoice:upload") && <QuickLink to="/app/invoices/upload" icon={Upload} label="Upload invoices" onClick={onClose} />}
        {can("gst:write") && <QuickLink to="/app/gst/import" icon={Receipt} label="Import GSTR-2B" onClick={onClose} />}
        {can("assistant:use") && <QuickLink to="/app/assistant" icon={Sparkles} label="Ask the assistant" onClick={onClose} />}
      </div>
      <p className="mb-2 mt-5 text-[11px] uppercase tracking-wider text-ink-500">Recent uploads</p>
      <div className="space-y-1">
        {(data?.items ?? []).map((i: any) => (
          <Link key={i.id} to={`/app/invoices/${i.id}`} onClick={onClose} className="flex items-center justify-between gap-2 rounded-lg px-2 py-1.5 text-sm hover:bg-ink-850">
            <span className="truncate text-ink-200">{i.vendor_name ?? i.invoice_number ?? "Processing…"}</span>
            <span className="text-[11px] text-ink-500">{relTime(i.created_at)}</span>
          </Link>
        ))}
      </div>
    </EdgePanel>
  );
}

const QuickLink = ({ to, icon: Icon, label, onClick }: any) => (
  <Link to={to} onClick={onClick} className="flex items-center gap-3 rounded-xl border border-ink-700 bg-ink-850 px-3 py-2.5 text-sm hover:border-cyan/40 hover:text-cyan">
    <Icon className="size-4" />{label}
  </Link>
);

function EdgePanel({ side, open, onClose, title, children }: { side: "left" | "right"; open: boolean; onClose: () => void; title: string; children: ReactNode }) {
  const x = side === "left" ? "-100%" : "100%";
  useEffect(() => {
    const h = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    if (open) window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [open, onClose]);
  return (
    <AnimatePresence>
      {open && (
        <>
          <motion.div className="fixed inset-0 z-40 bg-ink-950/40" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={onClose} />
          <motion.aside aria-label={title} initial={{ x }} animate={{ x: 0 }} exit={{ x }} transition={{ type: "spring", stiffness: 380, damping: 38 }}
            onMouseLeave={onClose}
            className={clsx("fixed bottom-0 top-0 z-50 w-[340px] max-w-[90vw] overflow-y-auto border-ink-700 bg-ink-900/95 p-5 backdrop-blur-xl scrollbar-thin",
              side === "left" ? "left-0 border-r" : "right-0 border-l")}>
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-sm font-semibold">{title}</h2>
              <button aria-label="Close panel" onClick={onClose} className="rounded-md p-1 text-ink-400 hover:bg-ink-750"><X className="size-4" /></button>
            </div>
            {children}
          </motion.aside>
        </>
      )}
    </AnimatePresence>
  );
}

export default function Layout({ children }: { children: ReactNode }) {
  const { user, org, logout } = useAuth();
  const [mobile, setMobile] = useState(false);
  const [right, setRight] = useState(false);
  const [left, setLeft] = useState(false);
  const [compact, setCompact] = useState(false);
  const [topHover, setTopHover] = useState(false);
  const reduce = useReducedMotion();
  const loc = useLocation();
  const timer = useRef<number | undefined>(undefined);

  useEffect(() => { setMobile(false); }, [loc.pathname]);
  useEffect(() => {
    const onScroll = () => setCompact(window.scrollY > 24);
    window.addEventListener("scroll", onScroll, { passive: true });
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  // Edge triggers (desktop, fine pointer only). Buttons provide the same panels for keyboard/touch users.
  useEffect(() => {
    if (!window.matchMedia("(pointer: fine)").matches) return;
    const onMove = (e: MouseEvent) => {
      window.clearTimeout(timer.current);
      if (e.clientX >= window.innerWidth - 4) timer.current = window.setTimeout(() => setRight(true), 220);
      else if (e.clientX <= 3) timer.current = window.setTimeout(() => setLeft(true), 220);
    };
    window.addEventListener("mousemove", onMove);
    return () => window.removeEventListener("mousemove", onMove);
  }, []);
  const showFull = !compact || topHover;

  return (
    <div className="min-h-screen lg:pl-64">
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-64 border-r border-ink-800 lg:block"><Sidebar /></aside>
      <AnimatePresence>
        {mobile && (
          <>
            <motion.div className="fixed inset-0 z-40 bg-ink-950/60 lg:hidden" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setMobile(false)} />
            <motion.aside className="fixed inset-y-0 left-0 z-50 w-72 border-r border-ink-800 lg:hidden" initial={{ x: "-100%" }} animate={{ x: 0 }} exit={{ x: "-100%" }}
              transition={{ type: "spring", stiffness: 380, damping: 38 }}>
              <Sidebar onNavigate={() => setMobile(false)} />
            </motion.aside>
          </>
        )}
      </AnimatePresence>

      <header onMouseEnter={() => setTopHover(true)} onMouseLeave={() => setTopHover(false)}
        className={clsx("sticky top-0 z-20 border-b backdrop-blur-xl transition-all duration-300", compact ? "border-ink-800 bg-ink-900/85" : "border-transparent bg-ink-900/40")}>
        <motion.div animate={{ height: showFull ? 64 : 48 }} transition={{ duration: reduce ? 0 : 0.25 }} className="flex items-center gap-3 px-4 md:px-8">
          <button className="rounded-lg p-2 text-ink-300 hover:bg-ink-800 lg:hidden" aria-label="Open menu" onClick={() => setMobile(true)}><Menu className="size-5" /></button>
          <button onClick={() => setLeft(true)} className="hidden items-center gap-2 rounded-lg px-2 py-1.5 text-xs text-ink-400 hover:bg-ink-800 hover:text-ink-200 md:flex" aria-label="Open quick actions">
            <Zap className="size-3.5" /> Quick actions
          </button>
          <div className="min-w-0 flex-1">
            <AnimatePresence initial={false}>
              {showFull && org && (
                <motion.p initial={{ opacity: 0, y: -4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -4 }} className="truncate text-xs text-ink-400">
                  {org.gstin ? <>GSTIN <span className="font-mono text-ink-300">{org.gstin}</span></> : org.business_type === "ca_firm" ? "CA firm workspace" : "GSTIN not set"}
                  {org.settings?.demo && <span className="ml-2 rounded bg-azure/15 px-1.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-azure">Demo mode · synthetic data</span>}
                </motion.p>
              )}
            </AnimatePresence>
          </div>
          <button onClick={() => setRight(true)} aria-label="Open notifications" className="relative rounded-lg p-2 text-ink-300 hover:bg-ink-800 hover:text-ink-100">
            <Bell className="size-[18px]" /><span className="absolute right-1.5 top-1.5 size-1.5 rounded-full bg-cyan" />
          </button>
          <Link to="/app/profile" className="hidden items-center gap-2 rounded-lg px-2 py-1 hover:bg-ink-800 sm:flex">
            <span className="grid size-7 place-items-center rounded-full bg-ink-700 text-[11px] font-semibold"><User className="size-3.5" /></span>
            <span className="max-w-[140px] truncate text-[13px] text-ink-200">{user?.name}</span>
          </Link>
          <button onClick={logout} aria-label="Sign out" className="rounded-lg p-2 text-ink-400 hover:bg-ink-800 hover:text-ink-100"><LogOut className="size-4" /></button>
        </motion.div>
      </header>

      <AnimatePresence mode="wait">
        <motion.main key={loc.pathname} initial={{ opacity: 0, y: reduce ? 0 : 8 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: reduce ? 0 : -4 }}
          transition={{ duration: 0.22, ease: [0.22, 1, 0.36, 1] }} className="mx-auto max-w-[1440px] px-4 pb-16 pt-6 md:px-8">
          {!org ? <NoOrg /> : children}
        </motion.main>
      </AnimatePresence>

      <AttentionPanel open={right} onClose={() => setRight(false)} />
      <QuickPanel open={left} onClose={() => setLeft(false)} />
    </div>
  );
}

function NoOrg() {
  return (
    <div className="mx-auto mt-20 max-w-md text-center">
      <Building2 className="mx-auto size-10 text-ink-400" />
      <h1 className="mt-4 text-xl font-semibold">Set up your organisation</h1>
      <p className="mt-2 text-sm text-ink-400">You are not part of any organisation yet. Create one, or ask an owner to add you.</p>
      <Link to="/onboarding" className="mt-6 inline-block rounded-lg bg-cyan px-4 py-2 text-sm font-medium text-ink-950">Create organisation</Link>
    </div>
  );
}
