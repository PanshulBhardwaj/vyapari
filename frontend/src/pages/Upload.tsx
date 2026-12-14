import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { AnimatePresence, motion } from "motion/react";
import clsx from "clsx";
import { CheckCircle2, CloudUpload, FileText, Image as ImageIcon, Loader2, XCircle } from "lucide-react";
import { api, errorText, getAccessToken, getOrgId, refreshSession } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Button, Callout, Card, PageHeader } from "../components/ui";

const ACCEPT = ["application/pdf", "image/png", "image/jpeg"];
const MAX = 10 * 1024 * 1024;
const STAGES = ["queued", "ocr", "extraction", "validation", "done"];
const STAGE_LABEL: Record<string, string> = { queued: "Queued", ocr: "Reading text (OCR)", extraction: "Extracting fields", validation: "GST checks & duplicates", done: "Ready for review", failed: "Failed" };

type Item = { key: string; file: File; progress: number; phase: "uploading" | "processing" | "done" | "error"; stage?: string; invoiceId?: string; error?: string; warning?: string };

function xhrUpload(file: File, key: string, onProgress: (p: number) => void): Promise<any> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/invoices/upload");
    const t = getAccessToken();
    if (t) xhr.setRequestHeader("Authorization", `Bearer ${t}`);
    const o = getOrgId();
    if (o) xhr.setRequestHeader("X-Org-Id", o);
    xhr.setRequestHeader("Idempotency-Key", key); // retries of the same pick never create a second invoice
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body: any = null;
      try { body = JSON.parse(xhr.responseText); } catch { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else reject(Object.assign(new Error(body?.detail ?? `Upload failed (${xhr.status})`), { status: xhr.status }));
    };
    xhr.onerror = () => reject(new Error("Network error during upload"));
    const fd = new FormData();
    fd.append("file", file);
    xhr.send(fd);
  });
}

export default function Upload() {
  const { can } = useAuth();
  const [items, setItems] = useState<Item[]>([]);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const timers = useRef<number[]>([]);
  useEffect(() => () => timers.current.forEach(clearInterval), []);

  const patch = (key: string, p: Partial<Item>) => setItems((xs) => xs.map((x) => (x.key === key ? { ...x, ...p } : x)));

  const poll = useCallback((key: string, id: string) => {
    const t = window.setInterval(async () => {
      try {
        const s = await api<any>(`/invoices/${id}/processing-status`);
        patch(key, { stage: s.stage });
        if (s.stage === "done" || s.stage === "failed") {
          clearInterval(t);
          patch(key, { phase: s.stage === "failed" ? "error" : "done", error: s.error ?? undefined });
        }
      } catch (e) {
        // Transient failures (e.g. the dev server restarting) should not end tracking; a 404 means the invoice is gone.
        if ((e as any)?.status === 404) { clearInterval(t); patch(key, { phase: "error", error: errorText(e) }); }
      }
    }, 1200);
    timers.current.push(t);
  }, []);

  const start = useCallback(async (file: File) => {
    const key = `${file.name}-${file.size}-${file.lastModified}`;
    if (!ACCEPT.includes(file.type)) {
      setItems((xs) => [{ key, file, progress: 0, phase: "error", error: "Only PDF, JPG and PNG files are supported." }, ...xs]);
      return;
    }
    if (file.size > MAX) {
      setItems((xs) => [{ key, file, progress: 0, phase: "error", error: "File is larger than 10 MB." }, ...xs]);
      return;
    }
    setItems((xs) => [{ key, file, progress: 0, phase: "uploading" }, ...xs.filter((x) => x.key !== key)]);
    try {
      let res;
      try { res = await xhrUpload(file, key, (p) => patch(key, { progress: p })); }
      catch (e: any) {
        if (e.status === 401 && (await refreshSession())) res = await xhrUpload(file, key, (p) => patch(key, { progress: p }));
        else throw e;
      }
      patch(key, { phase: "processing", invoiceId: res.invoice_id, stage: "queued", progress: 1, warning: res.warning ?? undefined });
      poll(key, res.invoice_id);
    } catch (e: any) {
      patch(key, { phase: "error", error: e.message });
    }
  }, [poll]);

  const onFiles = (files: FileList | null) => files && Array.from(files).slice(0, 20).forEach(start);

  if (!can("invoice:upload")) return <Callout t="warn">Your role cannot upload invoices in this organisation.</Callout>;

  return (
    <div>
      <PageHeader eyebrow="Invoices" title="Upload invoices" sub="PDF, JPG or PNG up to 10 MB each. Files are stored privately and processed in the background." />
      <div className="grid gap-5 lg:grid-cols-[1.1fr_1fr]">
        <div>
          <motion.div onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
            onDrop={(e) => { e.preventDefault(); setDrag(false); onFiles(e.dataTransfer.files); }}
            animate={{ scale: drag ? 1.01 : 1 }}
            className={clsx("surface relative flex flex-col items-center justify-center rounded-2xl border-2 border-dashed px-6 py-16 text-center transition-colors",
              drag ? "border-cyan bg-cyan/5" : "border-ink-600")}>
            <motion.div animate={{ y: drag ? -6 : 0 }} className="grid size-14 place-items-center rounded-2xl bg-cyan/10 ring-1 ring-cyan/30"><CloudUpload className="size-6 text-cyan" /></motion.div>
            <p className="mt-4 font-medium">Drag invoices here</p>
            <p className="mt-1 text-sm text-ink-400">or</p>
            <Button className="mt-3" variant="outline" onClick={() => input.current?.click()}>Choose files</Button>
            <input ref={input} type="file" multiple accept=".pdf,.png,.jpg,.jpeg" className="sr-only" onChange={(e) => { onFiles(e.target.files); e.target.value = ""; }} aria-label="Choose invoice files" />
          </motion.div>
          <Callout className="mt-4">
            An invoice counts in your books only after someone confirms it on the review screen, where uncertain fields are highlighted.
          </Callout>
        </div>
        <Card>
          <h3 className="mb-3 text-sm font-medium">This session</h3>
          {items.length === 0 && <p className="py-10 text-center text-sm text-ink-400">Uploaded files and their processing status appear here.</p>}
          <ul className="space-y-2">
            <AnimatePresence initial={false}>
              {items.map((it) => (
                <motion.li key={it.key} layout initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} className="rounded-xl border border-ink-700 bg-ink-850 p-3">
                  <div className="flex items-center gap-3">
                    {it.file.type === "application/pdf" ? <FileText className="size-4 text-ink-400" /> : <ImageIcon className="size-4 text-ink-400" />}
                    <span className="min-w-0 flex-1 truncate text-sm">{it.file.name}</span>
                    {it.phase === "done" ? <CheckCircle2 className="size-4 text-good" /> : it.phase === "error" ? <XCircle className="size-4 text-bad" /> : <Loader2 className="size-4 animate-spin text-cyan" />}
                  </div>
                  {it.phase === "uploading" && (
                    <div className="mt-2 h-1 overflow-hidden rounded-full bg-ink-700"><motion.div className="h-full bg-cyan" animate={{ width: `${it.progress * 100}%` }} /></div>
                  )}
                  {(it.phase === "processing" || it.phase === "done") && (
                    <div className="mt-2.5">
                      <div className="flex gap-1">{STAGES.map((s, i) => (
                        <div key={s} className={clsx("h-1 flex-1 rounded-full transition-colors duration-500", STAGES.indexOf(it.stage ?? "queued") >= i ? "bg-cyan" : "bg-ink-700")} />
                      ))}</div>
                      <div className="mt-1.5 flex items-center justify-between text-xs">
                        <span className="text-ink-400">{STAGE_LABEL[it.stage ?? "queued"]}</span>
                        {it.phase === "done" && it.invoiceId && <Link to={`/app/invoices/${it.invoiceId}`} className="font-medium text-cyan">Review →</Link>}
                      </div>
                    </div>
                  )}
                  {it.warning && <p className="mt-1.5 text-xs text-warn">{it.warning}</p>}
                  {it.error && (
                    <p className="mt-1.5 text-xs text-bad">{it.error} {it.invoiceId && <Link to={`/app/invoices/${it.invoiceId}`} className="underline">Open invoice</Link>}</p>
                  )}
                </motion.li>
              ))}
            </AnimatePresence>
          </ul>
        </Card>
      </div>
    </div>
  );
}
