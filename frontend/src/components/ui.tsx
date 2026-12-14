import { createContext, useCallback, useContext, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import { AlertTriangle, CheckCircle2, Info, Loader2, X, XCircle } from "lucide-react";

/* ------------------------------------------------------------------ Card with cursor-proximity glow */
export function Card({ className, children, as: As = "section", interactive = false, ...rest }:
  { className?: string; children: ReactNode; as?: any; interactive?: boolean } & Record<string, any>) {
  const ref = useRef<HTMLElement>(null);
  // Grid placement classes belong on the outer wrapper, which is the actual grid item.
  const parts = (className ?? "").split(/\s+/);
  const span = parts.filter((c) => /(^|:)(col|row)-span-/.test(c)).join(" ");
  const inner = parts.filter((c) => !/(^|:)(col|row)-span-/.test(c)).join(" ");
  const onMove = (e: React.MouseEvent) => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.setProperty("--mx", `${e.clientX - r.left}px`);
    el.style.setProperty("--my", `${e.clientY - r.top}px`);
  };
  return (
    <motion.div whileHover={interactive ? { y: -2 } : undefined} transition={{ type: "spring", stiffness: 400, damping: 30 }}
      className={clsx(className?.includes("h-full") && "h-full", span)}>
      <As ref={ref} onMouseMove={onMove} className={clsx("glow-card surface rounded-2xl border border-ink-700/80 p-5", inner)} {...rest}>
        {children}
      </As>
    </motion.div>
  );
}

export function CardTitle({ children, action, sub }: { children: ReactNode; action?: ReactNode; sub?: ReactNode }) {
  return (
    <div className="mb-4 flex items-start justify-between gap-3">
      <div>
        <h3 className="text-[13px] font-medium uppercase tracking-[0.08em] text-ink-300">{children}</h3>
        {sub && <p className="mt-1 text-xs text-ink-400">{sub}</p>}
      </div>
      {action}
    </div>
  );
}

/* ------------------------------------------------------------------ Buttons */
type BtnProps = ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "ghost" | "outline" | "danger"; size?: "sm" | "md"; loading?: boolean; icon?: ReactNode };
export function Button({ variant = "primary", size = "md", loading, icon, className, children, disabled, ...rest }: BtnProps) {
  const styles = {
    primary: "bg-cyan text-ink-950 hover:bg-cyan/90 shadow-[0_0_0_1px_rgb(34_211_238/0.4),0_8px_24px_-8px_rgb(34_211_238/0.5)]",
    ghost: "text-ink-200 hover:bg-ink-750 hover:text-ink-100",
    outline: "border border-ink-600 text-ink-100 hover:border-ink-500 hover:bg-ink-750",
    danger: "bg-bad/15 text-bad border border-bad/30 hover:bg-bad/25",
  }[variant];
  return (
    <motion.button whileTap={{ scale: 0.97 }} disabled={disabled || loading}
      className={clsx("inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-8 px-3 text-xs" : "h-10 px-4 text-sm", styles, className)}
      {...(rest as any)}>
      {loading ? <Loader2 className="size-4 animate-spin" /> : icon}
      {children}
    </motion.button>
  );
}

/* ------------------------------------------------------------------ Badges */
const tone = {
  good: "bg-good/10 text-good border-good/25", warn: "bg-warn/10 text-warn border-warn/25", bad: "bg-bad/10 text-bad border-bad/25",
  info: "bg-cyan/10 text-cyan border-cyan/25", muted: "bg-ink-700/60 text-ink-300 border-ink-600", blue: "bg-azure/10 text-azure border-azure/25",
};
export type Tone = keyof typeof tone;
export function Badge({ t = "muted", children, className }: { t?: Tone; children: ReactNode; className?: string }) {
  return <span className={clsx("inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap", tone[t], className)}>{children}</span>;
}

const STATUS: Record<string, [Tone, string]> = {
  uploaded: ["muted", "Queued"], processing: ["info", "Processing"], needs_review: ["warn", "Needs review"], confirmed: ["good", "Confirmed"],
  rejected: ["muted", "Rejected"], failed: ["bad", "Failed"], validated: ["good", "Validated"], warning: ["warn", "Warning"],
  matched: ["good", "Matched"], partially_matched: ["blue", "Partially matched"], mismatch: ["bad", "Mismatch"], missing_in_books: ["warn", "Missing in books"],
  missing_in_imported: ["warn", "Missing in GSTR-2B"], open: ["warn", "Open"], dismissed: ["muted", "Dismissed"], resolved: ["good", "Resolved"],
  pending: ["warn", "Pending"], partial: ["blue", "Partly paid"], paid: ["good", "Paid"],
};
export function StatusBadge({ s }: { s?: string | null }) {
  if (!s) return <Badge>—</Badge>;
  const [t, label] = STATUS[s] ?? ["muted", s.replace(/_/g, " ")];
  return <Badge t={t}>{label}</Badge>;
}

export function ConfidencePill({ c, value }: { c?: string | null; value?: number | null }) {
  const t: Tone = c === "high" ? "good" : c === "medium" ? "warn" : c === "low" ? "bad" : "muted";
  if (c === "low" && value === 0) return <Badge t="bad">missing</Badge>;
  return <Badge t={t}>{c === "n/a" || !c ? "not found" : `${c}${value != null ? ` · ${Math.round(value * 100)}%` : ""}`}</Badge>;
}

/* ------------------------------------------------------------------ States */
export const Spinner = ({ className }: { className?: string }) => <Loader2 className={clsx("size-5 animate-spin text-cyan", className)} />;
export const Skeleton = ({ className }: { className?: string }) => <div className={clsx("animate-pulse rounded-lg bg-ink-750", className)} />;

export function EmptyState({ icon, title, children, action }: { icon?: ReactNode; title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center gap-3 py-12 text-center">
      {icon && <div className="grid size-12 place-items-center rounded-2xl border border-ink-700 bg-ink-850 text-ink-300">{icon}</div>}
      <p className="font-medium text-ink-100">{title}</p>
      {children && <div className="max-w-md text-sm text-ink-400">{children}</div>}
      {action}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div role="alert" className="flex items-center justify-between gap-3 rounded-xl border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">
      <span className="flex items-center gap-2"><XCircle className="size-4 shrink-0" />{message}</span>
      {onRetry && <Button size="sm" variant="ghost" onClick={onRetry}>Retry</Button>}
    </div>
  );
}

export function Callout({ t = "info", children, className }: { t?: "info" | "warn" | "bad" | "good"; children: ReactNode; className?: string }) {
  const Icon = { info: Info, warn: AlertTriangle, bad: XCircle, good: CheckCircle2 }[t];
  const c = { info: "border-cyan/20 bg-cyan/5 text-ink-200", warn: "border-warn/25 bg-warn/5 text-ink-200", bad: "border-bad/30 bg-bad/5 text-ink-200", good: "border-good/25 bg-good/5 text-ink-200" }[t];
  const ic = { info: "text-cyan", warn: "text-warn", bad: "text-bad", good: "text-good" }[t];
  return <div className={clsx("flex gap-2.5 rounded-xl border px-3.5 py-2.5 text-[13px] leading-relaxed", c, className)}><Icon className={clsx("mt-0.5 size-4 shrink-0", ic)} /><div>{children}</div></div>;
}

export function PageHeader({ title, sub, actions, eyebrow }: { title: string; sub?: ReactNode; actions?: ReactNode; eyebrow?: string }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        {eyebrow && <p className="mb-1 text-xs font-medium uppercase tracking-[0.14em] text-cyan">{eyebrow}</p>}
        <h1 className="text-2xl font-semibold tracking-tight text-ink-100 md:text-[28px]">{title}</h1>
        {sub && <p className="mt-1 text-sm text-ink-400">{sub}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}

export function Field({ label, error, hint, children }: { label: string; error?: string; hint?: string; children: ReactNode }) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs font-medium text-ink-300">{label}</span>
      {children}
      {error ? <span className="mt-1 block text-xs text-bad">{error}</span> : hint ? <span className="mt-1 block text-xs text-ink-500">{hint}</span> : null}
    </label>
  );
}

export function Stat({ label, value, sub, accent }: { label: string; value: ReactNode; sub?: ReactNode; accent?: boolean }) {
  return (
    <div>
      <p className="text-xs text-ink-400">{label}</p>
      <p className={clsx("num mt-1 text-2xl font-semibold tracking-tight", accent ? "text-cyan" : "text-ink-100")}>{value}</p>
      {sub && <p className="mt-0.5 text-xs text-ink-400">{sub}</p>}
    </div>
  );
}

export function Segmented<T extends string>({ value, options, onChange }: { value: T; options: { value: T; label: string }[]; onChange: (v: T) => void }) {
  return (
    <div role="tablist" className="inline-flex rounded-lg border border-ink-700 bg-ink-850 p-0.5">
      {options.map((o) => (
        <button key={o.value} role="tab" aria-selected={value === o.value} onClick={() => onChange(o.value)}
          className={clsx("relative rounded-md px-3 py-1.5 text-xs font-medium transition-colors", value === o.value ? "text-ink-950" : "text-ink-300 hover:text-ink-100")}>
          {value === o.value && <motion.span layoutId={`seg-${options.map((x) => x.value).join("")}`} className="absolute inset-0 rounded-md bg-cyan" transition={{ type: "spring", stiffness: 500, damping: 40 }} />}
          <span className="relative">{o.label}</span>
        </button>
      ))}
    </div>
  );
}

export function Modal({ open, onClose, title, children, wide }: { open: boolean; onClose: () => void; title: string; children: ReactNode; wide?: boolean }) {
  return (
    <AnimatePresence>
      {open && (
        <motion.div className="fixed inset-0 z-50 grid place-items-center bg-ink-950/70 p-4 backdrop-blur-sm" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onMouseDown={onClose}>
          <motion.div role="dialog" aria-modal="true" aria-label={title} onMouseDown={(e) => e.stopPropagation()}
            initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 8, scale: 0.98 }}
            className={clsx("surface w-full rounded-2xl border border-ink-700 p-5", wide ? "max-w-2xl" : "max-w-md")}>
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-base font-semibold">{title}</h2>
              <button aria-label="Close" onClick={onClose} className="rounded-md p-1 text-ink-400 hover:bg-ink-750 hover:text-ink-100"><X className="size-4" /></button>
            </div>
            {children}
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/* ------------------------------------------------------------------ Toasts */
type Toast = { id: number; text: string; t: "good" | "bad" | "info" };
const ToastCtx = createContext<(text: string, t?: Toast["t"]) => void>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Toast[]>([]);
  const push = useCallback((text: string, t: Toast["t"] = "info") => {
    const id = Date.now() + Math.random();
    setItems((x) => [...x, { id, text, t }]);
    setTimeout(() => setItems((x) => x.filter((i) => i.id !== id)), 4500);
  }, []);
  return (
    <ToastCtx.Provider value={push}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed bottom-4 left-1/2 z-[60] flex w-full max-w-sm -translate-x-1/2 flex-col gap-2 px-4">
        <AnimatePresence>
          {items.map((i) => (
            <motion.div key={i.id} layout initial={{ opacity: 0, y: 20 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: 10 }}
              className={clsx("pointer-events-auto rounded-xl border px-4 py-3 text-sm shadow-2xl backdrop-blur",
                i.t === "good" ? "border-good/30 bg-ink-800/95 text-good" : i.t === "bad" ? "border-bad/30 bg-ink-800/95 text-bad" : "border-ink-600 bg-ink-800/95 text-ink-100")}>
              {i.text}
            </motion.div>
          ))}
        </AnimatePresence>
      </div>
    </ToastCtx.Provider>
  );
}

export function DemoTag() {
  return <Badge t="blue" className="uppercase tracking-wider">Synthetic demo data</Badge>;
}
