import { useEffect, useRef, useState, type FormEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import { Bot, Database, Languages, Send, User } from "lucide-react";
import { api, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { Badge, Card, PageHeader } from "../components/ui";

type Msg = { role: "user" | "assistant"; text: string; meta?: { period?: string; sources?: string[]; tool?: string; language?: string; interpreter?: string }; error?: boolean };

const SUGGESTIONS = [
  "How much did I spend this month?", "Which vendor received the highest payments?", "What is my outstanding payable amount?",
  "Is mahine kitna GST pay kiya?", "Kaun se invoices pe dhyan dena hai?", "Why did my expenses increase?", "What are my upcoming payments?", "इस महीने कितना ख़र्च हुआ?",
];

export default function Assistant() {
  const { org } = useAuth();
  const { data: history } = useApi<any[]>("/assistant/history?limit=20");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [lang, setLang] = useState<"auto" | "en" | "hinglish" | "hi">("auto");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (history) setMsgs(history.flatMap((h) => [{ role: "user", text: h.query }, { role: "assistant", text: h.answer, meta: { ...h.result_reference, tool: h.tool, language: h.language } }] as Msg[]));
  }, [history]);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth", block: "end" }); }, [msgs]);

  async function ask(text: string, e?: FormEvent) {
    e?.preventDefault();
    const query = text.trim();
    if (!query || busy) return;
    setQ("");
    setMsgs((m) => [...m, { role: "user", text: query }]);
    setBusy(true);
    try {
      const r = await api<any>("/assistant/query", { body: { query, language: lang } });
      setMsgs((m) => [...m, { role: "assistant", text: r.answer, meta: r }]);
    } catch (err) {
      setMsgs((m) => [...m, { role: "assistant", text: errorText(err), error: true }]);
    } finally { setBusy(false); }
  }

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col">
      <PageHeader eyebrow="AI Assistant" title="Ask about your finances" sub={`Answers come only from ${org?.name}'s confirmed records, computed by the backend.`}
        actions={<label className="flex items-center gap-2 text-xs text-ink-400"><Languages className="size-4" />
          <select className="field !w-auto !py-1.5" value={lang} onChange={(e) => setLang(e.target.value as any)} aria-label="Answer language">
            <option value="auto">Auto language</option><option value="en">English</option><option value="hinglish">Hinglish</option><option value="hi">हिन्दी</option>
          </select></label>} />
      <Card className="flex min-h-0 flex-1 flex-col !p-0">
        <div className="flex-1 space-y-4 overflow-y-auto p-5 scrollbar-thin" aria-live="polite">
          {msgs.length === 0 && (
            <div className="mx-auto max-w-xl py-10 text-center">
              <div className="mx-auto grid size-12 place-items-center rounded-2xl bg-cyan/10 ring-1 ring-cyan/30"><Bot className="size-5 text-cyan" /></div>
              <p className="mt-4 font-medium">Ask about spending, GST, payables or vendors</p>
              <p className="mt-1 text-sm text-ink-400">English, Hinglish or Hindi. Every figure comes from a database query on your confirmed invoices.</p>
            </div>
          )}
          <AnimatePresence initial={false}>
            {msgs.map((m, i) => (
              <motion.div key={i} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} className={clsx("flex gap-3", m.role === "user" && "flex-row-reverse")}>
                <span className={clsx("grid size-8 shrink-0 place-items-center rounded-full", m.role === "user" ? "bg-ink-700" : "bg-cyan/15 text-cyan")}>
                  {m.role === "user" ? <User className="size-4" /> : <Bot className="size-4" />}
                </span>
                <div className={clsx("max-w-[78%] rounded-2xl px-4 py-3 text-sm leading-relaxed", m.role === "user" ? "bg-ink-700 text-ink-100" : m.error ? "border border-bad/30 bg-bad/5 text-bad" : "border border-ink-700 bg-ink-850")}>
                  <p className="whitespace-pre-wrap">{m.text}</p>
                  {m.meta && m.role === "assistant" && (m.meta.period || m.meta.sources?.length) && (
                    <div className="mt-2.5 flex flex-wrap items-center gap-1.5 border-t border-ink-700 pt-2 text-[11px] text-ink-400">
                      <Database className="size-3" />
                      {m.meta.period && <Badge>{m.meta.period}</Badge>}
                      {m.meta.sources?.map((s) => <Badge key={s}>{s}</Badge>)}
                    </div>
                  )}
                </div>
              </motion.div>
            ))}
          </AnimatePresence>
          {busy && <div className="flex gap-3"><span className="grid size-8 place-items-center rounded-full bg-cyan/15 text-cyan"><Bot className="size-4" /></span>
            <div className="flex items-center gap-1 rounded-2xl border border-ink-700 bg-ink-850 px-4 py-3">{[0, 1, 2].map((d) => <motion.span key={d} className="size-1.5 rounded-full bg-cyan" animate={{ opacity: [0.3, 1, 0.3] }} transition={{ repeat: Infinity, duration: 1, delay: d * 0.15 }} />)}</div></div>}
          <div ref={end} />
        </div>
        <div className="border-t border-ink-700 p-3">
          <div className="mb-2 flex gap-2 overflow-x-auto pb-1 scrollbar-thin">
            {SUGGESTIONS.map((s) => <button key={s} onClick={() => ask(s)} disabled={busy} className="shrink-0 rounded-full border border-ink-700 px-3 py-1 text-xs text-ink-300 hover:border-cyan/40 hover:text-cyan disabled:opacity-50">{s}</button>)}
          </div>
          <form onSubmit={(e) => ask(q, e)} className="flex gap-2">
            <input className="field" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. Pichle mahine sabse zyada kharcha kis vendor par hua?" maxLength={500} aria-label="Your question" />
            <motion.button whileTap={{ scale: 0.94 }} type="submit" disabled={busy || !q.trim()} aria-label="Send" className="grid size-10 shrink-0 place-items-center rounded-lg bg-cyan text-ink-950 disabled:opacity-40"><Send className="size-4" /></motion.button>
          </form>
        </div>
      </Card>
    </div>
  );
}
