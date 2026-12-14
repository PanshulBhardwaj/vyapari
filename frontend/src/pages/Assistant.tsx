import { useEffect, useRef, useState, type FormEvent } from "react";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import { Bot, Database, Languages, Mic, MicOff, Send, User, Volume2, VolumeX } from "lucide-react";
import { api, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { Badge, Card, PageHeader } from "../components/ui";

type Msg = { role: "user" | "assistant"; text: string; meta?: { period?: string; sources?: string[]; tool?: string; language?: string; interpreter?: string }; error?: boolean };

const SUGGESTIONS = [
  "How much did I spend this month?", "Which vendor received the highest payments?", "What is my outstanding payable amount?",
  "Is mahine kitna GST pay kiya?", "Kaun se invoices pe dhyan dena hai?", "Why did my expenses increase?", "What are my upcoming payments?", "इस महीने कितना ख़र्च हुआ?",
];

// Browser speech APIs: recognition works in Chrome and Edge (audio is processed by the browser's speech
// service); speech output works in all modern browsers. Nothing is recorded or sent to VyaparAI's server.
const Recognition: any = typeof window !== "undefined" ? (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition : null;
type MicLang = "en-IN" | "hi-IN";
const DEVANAGARI = /[\u0900-\u097F]/;
const store = { get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* storage off */ } } };

/** Higher = more natural. Edge's "Online (Natural)" neural voices and Chrome's Google voices sound far
 *  better than the offline system voices, and Indian-English/Hindi voices read ₹ amounts and Hinglish best. */
function voiceScore(v: SpeechSynthesisVoice, want: string) {
  const n = v.name.toLowerCase();
  let s = 0;
  if (/natural|neural|online/.test(n)) s += 6;
  if (n.includes("google")) s += 4;
  if (v.lang === want) s += 5; else if (v.lang.startsWith(want.slice(0, 2))) s += 2;
  if (v.lang.endsWith("-IN")) s += 2;
  if (/neerja|swara|prabhat|madhur|aarav|kavya|heera|ravi|kalpana|hemant/.test(n)) s += 1;
  return s;
}

function bestVoice(voices: SpeechSynthesisVoice[], want: string) {
  return [...voices].filter((v) => v.lang.startsWith(want.slice(0, 2))).sort((a, b) => voiceScore(b, want) - voiceScore(a, want))[0];
}

function speak(text: string, voices: SpeechSynthesisVoice[], chosen: string | null) {
  if (!("speechSynthesis" in window)) return;
  window.speechSynthesis.cancel();
  const hindi = DEVANAGARI.test(text);
  const want = hindi ? "hi-IN" : "en-IN";
  // Read ₹1,23,456.00 as "1,23,456 rupees" instead of "rupee sign one comma..."
  const spoken = text.replace(/₹\s?([\d,]+)(?:\.00)?(\.\d{2})?/g, (_, n, p) => `${n}${p ?? ""} ${hindi ? "रुपये" : "rupees"}`);
  const u = new SpeechSynthesisUtterance(spoken);
  const picked = !hindi && chosen ? voices.find((v) => v.name === chosen) : undefined;
  const voice = picked ?? bestVoice(voices, want);
  u.lang = voice?.lang ?? want;
  if (voice) u.voice = voice;
  u.rate = 1.0;
  u.pitch = 1.0;
  window.speechSynthesis.speak(u);
}

function useVoices() {
  const [voices, setVoices] = useState<SpeechSynthesisVoice[]>([]);
  useEffect(() => {
    if (!("speechSynthesis" in window)) return;
    const load = () => setVoices(window.speechSynthesis.getVoices());
    load();
    window.speechSynthesis.addEventListener("voiceschanged", load);
    return () => window.speechSynthesis.removeEventListener("voiceschanged", load);
  }, []);
  return voices;
}

export default function Assistant() {
  const { org } = useAuth();
  const { data: history } = useApi<any[]>("/assistant/history?limit=20");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [q, setQ] = useState("");
  const [lang, setLang] = useState<"auto" | "en" | "hinglish" | "hi">("auto");
  const [busy, setBusy] = useState(false);
  const [listening, setListening] = useState(false);
  const [readAloud, setReadAloud] = useState(false);
  const [voiceError, setVoiceError] = useState<string | null>(null);
  const [micLang, setMicLang] = useState<MicLang>(() => (store.get("vy.micLang") as MicLang) || "hi-IN");
  const voices = useVoices();
  const [voiceName, setVoiceName] = useState<string | null>(() => store.get("vy.voice"));
  const englishVoices = voices.filter((v) => v.lang.startsWith("en")).sort((a, b) => voiceScore(b, "en-IN") - voiceScore(a, "en-IN"));
  const say = (text: string) => speak(text, voices, voiceName);
  const rec = useRef<any>(null);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => () => { rec.current?.abort?.(); if ("speechSynthesis" in window) window.speechSynthesis.cancel(); }, []);

  function toggleMic() {
    if (!Recognition) return;
    if (listening) { rec.current?.stop(); return; }
    const r = new Recognition();
    // hi-IN understands Hindi, Hinglish and English words mixed together; en-IN suits English-only speech.
    r.lang = micLang;
    r.interimResults = true;
    r.maxAlternatives = 1;
    let finalText = "";
    r.onresult = (ev: any) => {
      let interim = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const t = ev.results[i][0].transcript;
        if (ev.results[i].isFinal) finalText += t; else interim += t;
      }
      setQ((finalText + interim).trim());
    };
    r.onerror = (ev: any) => {
      setListening(false);
      const why: Record<string, string> = {
        "not-allowed": "Microphone access is blocked. Click the lock icon left of the address bar, allow Microphone, then reload the page.",
        "service-not-allowed": "This browser blocks speech recognition. Use Google Chrome or Microsoft Edge.",
        "audio-capture": "No microphone found. Check Windows Settings → Privacy & security → Microphone, and that a mic is plugged in.",
        "network": "Speech recognition needs an internet connection (Chrome sends audio to Google's speech service). Check your connection.",
        "no-speech": "Didn't hear anything. Click the mic and start speaking within a few seconds.",
        "language-not-supported": "This language isn't supported for speech here. Switch the language to English.",
      };
      if (ev?.error !== "aborted") setVoiceError(why[ev?.error] ?? `Voice input stopped (${ev?.error ?? "unknown error"}).`);
    };
    r.onend = () => { setListening(false); if (finalText.trim()) ask(finalText.trim()); };
    rec.current = r;
    setVoiceError(null);
    setListening(true);
    try { r.start(); } catch { setListening(false); setVoiceError("Voice input could not start. Reload the page and try again."); }
  }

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
      if (readAloud) say(r.answer);
    } catch (err) {
      setMsgs((m) => [...m, { role: "assistant", text: errorText(err), error: true }]);
    } finally { setBusy(false); }
  }

  return (
    <div className="flex h-[calc(100vh-8rem)] flex-col">
      <PageHeader eyebrow="AI Assistant" title="Ask about your finances" sub={`Answers come only from ${org?.name}'s confirmed records, computed by the backend.`}
        actions={<div className="flex items-center gap-3">
          <button onClick={() => { setReadAloud(!readAloud); if (readAloud && "speechSynthesis" in window) window.speechSynthesis.cancel(); }} aria-pressed={readAloud}
            className={clsx("flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs", readAloud ? "border-cyan/50 text-cyan" : "border-ink-700 text-ink-400 hover:text-ink-200")}>
            {readAloud ? <Volume2 className="size-3.5" /> : <VolumeX className="size-3.5" />}Read answers aloud</button>
          {englishVoices.length > 0 && (
            <select className="field !w-auto !py-1.5 text-xs" aria-label="Voice for English and Hinglish answers" value={voiceName ?? ""}
              onChange={(e) => { setVoiceName(e.target.value || null); store.set("vy.voice", e.target.value); if (e.target.value) speak("Is mahine aapne 17,888 rupees kharch kiye.", voices, e.target.value); }}>
              <option value="">Voice: best available</option>
              {englishVoices.slice(0, 12).map((v) => <option key={v.name} value={v.name}>{v.name.replace(/^Microsoft |^Google /, "").replace(/ - .*$/, "")} ({v.lang})</option>)}
            </select>
          )}
          <label className="flex items-center gap-2 text-xs text-ink-400"><Languages className="size-4" />
          <select className="field !w-auto !py-1.5" value={lang} onChange={(e) => setLang(e.target.value as any)} aria-label="Answer language">
            <option value="auto">Auto language</option><option value="en">English</option><option value="hinglish">Hinglish</option><option value="hi">हिन्दी</option>
          </select></label></div>} />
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
                  {m.role === "assistant" && !m.error && "speechSynthesis" in window && (
                    <button onClick={() => say(m.text)} className="mt-1.5 inline-flex items-center gap-1 text-[11px] text-ink-500 hover:text-cyan" aria-label="Read this answer aloud"><Volume2 className="size-3" />Listen</button>
                  )}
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
          {voiceError && <p role="alert" className="mb-2 rounded-lg border border-warn/30 bg-warn/5 px-3 py-2 text-xs text-warn">{voiceError}</p>}
          <form onSubmit={(e) => ask(q, e)} className="flex gap-2">
            <input className="field" value={q} onChange={(e) => setQ(e.target.value)} placeholder={listening ? "Listening… speak your question" : "e.g. Pichle mahine sabse zyada kharcha kis vendor par hua?"} maxLength={500} aria-label="Your question" />
            {Recognition && (
              <div role="group" aria-label="Language you will speak" className="flex shrink-0 rounded-lg border border-ink-700 p-0.5 text-xs">
                {(["hi-IN", "en-IN"] as MicLang[]).map((l) => (
                  <button key={l} type="button" aria-pressed={micLang === l} onClick={() => { setMicLang(l); store.set("vy.micLang", l); }}
                    title={l === "hi-IN" ? "Speak Hindi or Hinglish" : "Speak English"}
                    className={clsx("rounded-md px-2 py-1.5", micLang === l ? "bg-cyan text-ink-950" : "text-ink-400 hover:text-ink-100")}>{l === "hi-IN" ? "हि" : "EN"}</button>
                ))}
              </div>
            )}
            {Recognition && (
              <motion.button whileTap={{ scale: 0.94 }} type="button" onClick={toggleMic} aria-pressed={listening} aria-label={listening ? "Stop listening" : "Ask by voice"}
                title={micLang === "hi-IN" ? "Speak in Hindi or Hinglish" : "Speak in English"}
                className={clsx("relative grid size-10 shrink-0 place-items-center rounded-lg border", listening ? "border-bad/50 bg-bad/10 text-bad" : "border-ink-600 text-ink-300 hover:text-cyan")}>
                {listening && <motion.span className="absolute inset-0 rounded-lg border border-bad/60" animate={{ scale: [1, 1.25], opacity: [0.8, 0] }} transition={{ repeat: Infinity, duration: 1.2 }} />}
                {listening ? <MicOff className="size-4" /> : <Mic className="size-4" />}
              </motion.button>
            )}
            <motion.button whileTap={{ scale: 0.94 }} type="submit" disabled={busy || !q.trim()} aria-label="Send" className="grid size-10 shrink-0 place-items-center rounded-lg bg-cyan text-ink-950 disabled:opacity-40"><Send className="size-4" /></motion.button>
          </form>
        </div>
      </Card>
    </div>
  );
}
