import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { motion } from "motion/react";
import clsx from "clsx";
import { AlertTriangle, ArrowLeft, Check, CheckCircle2, Copy, Loader2, Plus, RefreshCw, Save, ShieldAlert, Trash2, XCircle } from "lucide-react";
import { api, ApiError, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { fmtDate, fmtDateTime, inr } from "../lib/format";
import { Badge, Button, Callout, Card, CardTitle, ConfidencePill, ErrorState, Field, Modal, PageHeader, Skeleton, StatusBadge, useToast } from "../components/ui";

const HEADER_FIELDS: [string, string, string?][] = [
  ["vendor_name", "Vendor name"], ["vendor_gstin", "Vendor GSTIN", "mono"], ["invoice_number", "Invoice number", "mono"], ["invoice_date", "Invoice date", "date"],
  ["due_date", "Due date", "date"], ["buyer_gstin", "Buyer GSTIN", "mono"], ["place_of_supply", "Place of supply (state code)", "mono"], ["po_reference", "PO reference"], ["category", "Category"],
];
const AMOUNT_FIELDS: [string, string][] = [["taxable_value", "Taxable value"], ["cgst", "CGST"], ["sgst", "SGST"], ["igst", "IGST"], ["cess", "Cess"], ["other_charges", "Other charges"], ["round_off", "Round off"], ["total", "Invoice total"]];
const ITEM_COLS: [string, string, string][] = [["description", "Description", "w-[30%]"], ["hsn", "HSN/SAC", "w-20"], ["quantity", "Qty", "w-16"], ["unit", "Unit", "w-16"], ["rate", "Rate", "w-24"], ["discount", "Disc.", "w-20"], ["gst_rate", "GST %", "w-16"], ["taxable_value", "Taxable", "w-28"]];
const STAGES = ["queued", "ocr", "extraction", "validation", "done"];

const str = (v: any) => (v === null || v === undefined ? "" : String(v));

export default function InvoiceReview() {
  const { id } = useParams();
  const { data: inv, error, loading, reload, setData } = useApi<any>(`/invoices/${id}`);
  if (error) return <ErrorState message={error} onRetry={reload} />;
  if (loading && !inv) return <div className="grid gap-4 lg:grid-cols-2"><Skeleton className="h-[70vh]" /><Skeleton className="h-[70vh]" /></div>;
  if (!inv) return null;
  if (inv.status === "uploaded" || inv.status === "processing") return <Processing id={inv.id} onDone={reload} />;
  return <ReviewBody inv={inv} setInv={setData} reload={reload} />;
}

function Processing({ id, onDone }: { id: string; onDone: () => void }) {
  const [s, setS] = useState<any>(null);
  const toast = useToast();
  useEffect(() => {
    const t = setInterval(async () => {
      try {
        const st = await api<any>(`/invoices/${id}/processing-status`);
        setS(st);
        if (st.stage === "done" || st.stage === "failed") {
          clearInterval(t);
          if (st.stage === "done") toast(st.llm_provider === "rules"
            ? "Reprocessed with the built-in rule-based reader. The same file gives the same result; add an LLM API key in backend/.env for a different reading."
            : `Reprocessed with ${st.llm_provider}.`, "info");
          onDone();
        }
      } catch { /* backend restarting: keep polling, it re-queues interrupted jobs on startup */ }
    }, 1000);
    return () => clearInterval(t);
  }, [id, onDone]);
  const idx = STAGES.indexOf(s?.stage ?? "queued");
  return (
    <div className="mx-auto mt-10 max-w-lg">
      <Card>
        <div className="flex items-center gap-3"><Loader2 className="size-5 animate-spin text-cyan" /><h1 className="text-lg font-semibold">Processing invoice</h1></div>
        <ol className="mt-6 space-y-3">
          {["Queued", "Reading text (OCR)", "Extracting fields", "GST checks and duplicate detection"].map((l, i) => (
            <li key={l} className="flex items-center gap-3 text-sm">
              <span className={clsx("grid size-6 place-items-center rounded-full border text-[11px]", i < idx ? "border-good/40 bg-good/10 text-good" : i === idx ? "border-cyan/50 text-cyan" : "border-ink-600 text-ink-500")}>
                {i < idx ? <Check className="size-3.5" /> : i + 1}
              </span>
              <span className={i <= idx ? "text-ink-100" : "text-ink-500"}>{l}</span>
              {i === idx && <motion.span className="ml-auto h-1 w-16 overflow-hidden rounded-full bg-ink-700"><motion.span className="block h-full w-1/2 bg-cyan" animate={{ x: ["-100%", "200%"] }} transition={{ repeat: Infinity, duration: 1.1 }} /></motion.span>}
            </li>
          ))}
        </ol>
        <p className="mt-5 text-xs text-ink-500">You can leave this page; processing continues in the background.</p>
      </Card>
    </div>
  );
}

function DocumentViewer({ invoiceId }: { invoiceId: string }) {
  const [src, setSrc] = useState<{ url: string; mime: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    let revoke: string | null = null;
    (async () => {
      try {
        const link = await api<any>(`/invoices/${invoiceId}/document`);
        const r = await fetch(link.url, { credentials: "same-origin" });
        if (!r.ok) throw new Error("Could not load the document");
        const blob = await r.blob();
        revoke = URL.createObjectURL(blob);
        setSrc({ url: revoke, mime: link.mime_type });
      } catch (e) { setErr(e instanceof Error ? e.message : errorText(e)); }
    })();
    return () => { if (revoke) URL.revokeObjectURL(revoke); };
  }, [invoiceId]);
  if (err) return <ErrorState message={err} />;
  if (!src) return <Skeleton className="h-full min-h-[60vh]" />;
  return src.mime === "application/pdf"
    ? <iframe title="Original invoice" src={`${src.url}#toolbar=0&view=FitH`} className="h-full min-h-[70vh] w-full rounded-xl bg-white" />
    : <img alt="Original invoice" src={src.url} className="w-full rounded-xl" />;
}

function ReviewBody({ inv, setInv, reload }: { inv: any; setInv: (d: any) => void; reload: () => void }) {
  const { can } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const editable = inv.status === "needs_review" || inv.status === "failed" || inv.status === "rejected";
  const canEdit = editable && can("invoice:review") && inv.status !== "rejected";
  const initial = useMemo<Record<string, any>>(() => ({
    ...Object.fromEntries([...HEADER_FIELDS, ...AMOUNT_FIELDS].map(([k]) => [k, str(inv[k])])),
    items: inv.items.map((it: any) => Object.fromEntries(ITEM_COLS.map(([k]) => [k, str(it[k])]))),
  }), [inv]);
  const [form, setForm] = useState<any>(initial);
  const [fieldErr, setFieldErr] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [overrideOpen, setOverrideOpen] = useState(false);
  const [rejectOpen, setRejectOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [payOpen, setPayOpen] = useState(false);
  useEffect(() => { setForm(initial); }, [initial]);

  const conf = Object.fromEntries((inv.extraction ?? []).map((e: any) => [e.field_name, e]));
  const dirty = JSON.stringify(form) !== JSON.stringify(initial);
  const failed = inv.validations.filter((v: any) => v.status === "failed");
  const openDups = inv.duplicates.filter((d: any) => d.status === "open");
  const REQUIRED: [string, string][] = [["vendor_name", "vendor name"], ["invoice_number", "invoice number"], ["invoice_date", "invoice date"], ["total", "invoice total"]];
  const missingRequired = REQUIRED.filter(([k]) => !String(form[k] ?? "").trim()).map(([, l]) => l);

  const payload = () => {
    const out: any = {};
    for (const [k] of [...HEADER_FIELDS, ...AMOUNT_FIELDS]) if (form[k] !== initial[k]) out[k] = form[k] === "" ? null : form[k];
    if (JSON.stringify(form.items) !== JSON.stringify(initial.items)) {
      out.items = form.items.map((it: any) => Object.fromEntries(Object.entries(it).map(([k, v]) => [k, v === "" ? null : v])));
    }
    return out;
  };

  async function save() {
    setBusy("save"); setFieldErr({});
    try {
      const d = await api(`/invoices/${inv.id}`, { method: "PATCH", body: payload() });
      setInv(d);
      toast("Corrections saved and re-validated", "good");
    } catch (e) {
      if (e instanceof ApiError) setFieldErr(e.fields);
      toast(errorText(e), "bad");
    } finally { setBusy(null); }
  }

  async function confirm(override?: string) {
    setBusy("confirm");
    try {
      if (dirty) await api(`/invoices/${inv.id}`, { method: "PATCH", body: payload() });
      const d = await api(`/invoices/${inv.id}/confirm`, { body: override ? { override_reason: override } : {} });
      setInv(d); setOverrideOpen(false);
      toast("Invoice confirmed and added to your records", "good");
    } catch (e) {
      if (e instanceof ApiError && e.status === 422 && !override) setOverrideOpen(true);
      else toast(errorText(e), "bad");
    } finally { setBusy(null); }
  }

  async function act(path: string, body: any, msg: string) {
    setBusy(path);
    try { const d = await api(`/invoices/${inv.id}/${path}`, { body }); if (d?.id) setInv(d); toast(msg, "good"); if (path === "reprocess") reload(); }
    catch (e) { toast(errorText(e), "bad"); } finally { setBusy(null); }
  }

  const setItem = (i: number, k: string, v: string) => setForm((f: any) => ({ ...f, items: f.items.map((it: any, j: number) => (j === i ? { ...it, [k]: v } : it)) }));

  return (
    <div>
      <Link to="/app/invoices" className="mb-3 inline-flex items-center gap-1 text-xs text-ink-400 hover:text-ink-200"><ArrowLeft className="size-3.5" />Invoices</Link>
      <PageHeader title={inv.vendor_name ?? "Invoice review"}
        sub={<span className="flex flex-wrap items-center gap-2"><StatusBadge s={inv.status} /><span>GST check:</span><StatusBadge s={inv.validation_status} />
          {inv.is_demo && <Badge t="blue">synthetic demo</Badge>}<span className="text-ink-500">{inv.document?.filename}</span></span>}
        actions={<>
          {canEdit && <Button variant="outline" size="sm" icon={<RefreshCw className="size-3.5" />} loading={busy === "reprocess"} onClick={() => { if (window.confirm("Read the file again? This replaces the current field values, including any corrections you have made.")) act("reprocess", {}, "Reprocessing started"); }}>Reprocess</Button>}
          {canEdit && <Button variant="danger" size="sm" icon={<XCircle className="size-3.5" />} onClick={() => setRejectOpen(true)}>Reject</Button>}
          {canEdit && <Button variant="outline" size="sm" icon={<Save className="size-3.5" />} disabled={!dirty} loading={busy === "save"} onClick={save}>Save corrections</Button>}
          {canEdit && can("invoice:confirm") && <Button size="sm" icon={<CheckCircle2 className="size-3.5" />} loading={busy === "confirm"} onClick={() => confirm()}>Confirm invoice</Button>}
        </>} />

      {inv.status === "failed" && <Callout t="bad" className="mb-4">{inv.status_message} You can enter the details manually below, or reprocess.</Callout>}
      {inv.status === "confirmed" && <Callout t="good" className="mb-4">Confirmed {fmtDateTime(inv.confirmed_at)}. {inv.override_reason && <>Confirmed with override: “{inv.override_reason}”.</>}</Callout>}
      {inv.status === "rejected" && <Callout t="warn" className="mb-4">Rejected: {inv.status_message}</Callout>}

      <div className="grid gap-5 xl:grid-cols-[minmax(0,5fr)_minmax(0,7fr)]">
        <div className="xl:sticky xl:top-20 xl:h-[calc(100vh-6rem)]">
          <Card className="h-full !p-2"><DocumentViewer invoiceId={inv.id} /></Card>
          {inv.document && <p className="mt-2 text-[11px] text-ink-500">Text read with {inv.document.ocr_engine ?? "—"}{inv.document.ocr_confidence != null && ` · OCR confidence ${Math.round(inv.document.ocr_confidence * 100)}%`}</p>}
        </div>

        <div className="space-y-5">
          {openDups.length > 0 && (
            <Card className="border-warn/30">
              <CardTitle>Possible duplicate</CardTitle>
              {openDups.map((d: any) => (
                <div key={d.id} className="flex flex-wrap items-center gap-3 text-sm">
                  <Copy className="size-4 text-warn" />
                  <span className="flex-1">Looks like <Link to={`/app/invoices/${d.duplicate_of_id}`} className="font-mono text-cyan">{d.duplicate_of_number ?? "another invoice"}</Link>: {d.reasons.join("; ")}.</span>
                  {can("invoice:review") && <>
                    <Button size="sm" variant="outline" onClick={() => act(`duplicates/${d.id}`, { decision: "not_duplicate" }, "Marked as not a duplicate")}>Not a duplicate</Button>
                    <Button size="sm" variant="danger" onClick={() => act(`duplicates/${d.id}`, { decision: "confirmed_duplicate" }, "Marked as duplicate. Reject it to keep it out of totals.")}>It is a duplicate</Button>
                  </>}
                </div>
              ))}
            </Card>
          )}

          {inv.anomalies.length > 0 && (
            <Card className="border-cyan/25">
              <CardTitle sub="Unusual compared with your past invoices. Check the documents before paying.">Anomaly alerts</CardTitle>
              <ul className="space-y-3">
                {inv.anomalies.map((a: any) => (
                  <li key={a.id} className="flex gap-3 text-sm">
                    <ShieldAlert className="mt-0.5 size-4 shrink-0 text-cyan" />
                    <div className="flex-1"><p>{a.explanation}</p><p className="mt-0.5 text-xs text-ink-400">{a.recommended_action}</p></div>
                    <StatusBadge s={a.status} />
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <Card>
            <CardTitle sub="Check amber and red fields against the document.">Invoice details</CardTitle>
            <div className="grid gap-4 sm:grid-cols-2">
              {HEADER_FIELDS.map(([k, label, kind]) => (
                <FieldRow key={k} label={label} c={conf[k]} error={fieldErr[k]}>
                  <input className={clsx("field", kind === "mono" && "font-mono uppercase")} type={kind === "date" ? "date" : "text"} disabled={!canEdit}
                    value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} aria-invalid={!!fieldErr[k]} />
                </FieldRow>
              ))}
            </div>
          </Card>

          <Card>
            <CardTitle sub="Totals are recalculated from these lines when you save." action={conf.items && <ConfidencePill c={conf.items.confidence_category} />}>Line items</CardTitle>
            <div className="overflow-x-auto">
              <table className="w-full min-w-[720px] text-sm">
                <thead><tr className="text-left text-[11px] text-ink-500">{ITEM_COLS.map(([k, l, w]) => <th key={k} className={clsx("pb-2 pr-2 font-normal", w)}>{l}</th>)}<th className="w-8" /></tr></thead>
                <tbody>
                  {form.items.map((it: any, i: number) => (
                    <tr key={i} className="border-t border-ink-750">
                      {ITEM_COLS.map(([k]) => (
                        <td key={k} className="py-1.5 pr-2"><input className={clsx("field !px-2 !py-1.5", k !== "description" && "num")} disabled={!canEdit} value={it[k]}
                          aria-label={`Line ${i + 1} ${k}`} aria-invalid={!!fieldErr[`items.${i}.${k}`]} onChange={(e) => setItem(i, k, e.target.value)} /></td>
                      ))}
                      <td>{canEdit && <button aria-label={`Remove line ${i + 1}`} onClick={() => setForm({ ...form, items: form.items.filter((_: any, j: number) => j !== i) })} className="rounded p-1 text-ink-500 hover:text-bad"><Trash2 className="size-3.5" /></button>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {form.items.length === 0 && <p className="py-4 text-center text-sm text-ink-400">No line items were extracted.</p>}
            </div>
            {canEdit && <Button size="sm" variant="ghost" className="mt-2" icon={<Plus className="size-3.5" />}
              onClick={() => setForm({ ...form, items: [...form.items, Object.fromEntries(ITEM_COLS.map(([k]) => [k, ""]))] })}>Add line</Button>}
            {Object.keys(fieldErr).some((k) => k.startsWith("items")) && <p className="mt-2 text-xs text-bad">Some line values are invalid: {Object.entries(fieldErr).filter(([k]) => k.startsWith("items")).map(([k, v]) => `${k.replace("items.", "line ")}: ${v}`).join("; ")}</p>}
          </Card>

          <Card>
            <CardTitle>Amounts</CardTitle>
            <div className="grid gap-4 sm:grid-cols-4">
              {AMOUNT_FIELDS.map(([k, label]) => (
                <FieldRow key={k} label={label} c={conf[k]} error={fieldErr[k]}>
                  <input className="field num text-right" inputMode="decimal" disabled={!canEdit} value={form[k]} onChange={(e) => setForm({ ...form, [k]: e.target.value })} aria-invalid={!!fieldErr[k]} />
                </FieldRow>
              ))}
            </div>
            <div className="mt-4 grid grid-cols-3 gap-3 rounded-xl border border-ink-700 bg-ink-850 p-3 text-xs">
              <div><p className="text-ink-500">Recomputed taxable</p><p className="num mt-0.5 text-sm">{inr(inv.computed_taxable_value)}</p></div>
              <div><p className="text-ink-500">Recomputed tax</p><p className="num mt-0.5 text-sm">{inr(inv.computed_tax)}</p></div>
              <div><p className="text-ink-500">Recomputed total</p><p className="num mt-0.5 text-sm">{inr(inv.computed_total)}</p></div>
            </div>
          </Card>

          <Card>
            <CardTitle sub={`Rules version ${inv.validations[0]?.rule_version ?? "—"}`}>GST validation</CardTitle>
            <ul className="space-y-2">
              {inv.validations.map((v: any) => (
                <li key={v.rule_id} className="flex gap-3 text-sm">
                  {v.status === "validated" ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-good" /> : v.status === "failed" ? <XCircle className="mt-0.5 size-4 shrink-0 text-bad" /> : <AlertTriangle className="mt-0.5 size-4 shrink-0 text-warn" />}
                  <span className="flex-1">{v.explanation}</span>
                  <span className="font-mono text-[11px] text-ink-500">{v.rule_id}</span>
                </li>
              ))}
            </ul>
          </Card>

          {inv.status === "confirmed" && inv.payment && (
            <Card>
              <CardTitle action={can("payment:write") && inv.payment.status !== "paid" && <Button size="sm" variant="outline" onClick={() => setPayOpen(true)}>Record payment</Button>}>Payment</CardTitle>
              <div className="grid grid-cols-2 gap-4 sm:grid-cols-4 text-sm">
                <div><p className="text-xs text-ink-500">Status</p><StatusBadge s={inv.payment.status} /></div>
                <div><p className="text-xs text-ink-500">Due</p><p>{fmtDate(inv.payment.due_date)}</p></div>
                <div><p className="text-xs text-ink-500">Paid</p><p className="num">{inr(inv.payment.amount_paid)}</p></div>
                <div><p className="text-xs text-ink-500">Outstanding</p><p className="num">{inr(Number(inv.payment.amount) - Number(inv.payment.amount_paid))}</p></div>
              </div>
            </Card>
          )}

          <ExtractionHistory rows={inv.extraction} />
        </div>
      </div>

      <Modal open={overrideOpen} onClose={() => setOverrideOpen(false)} title="Confirm despite open issues?">
        <div className="space-y-3 text-sm">
          {missingRequired.length > 0 ? (
            <>
              <Callout t="warn">Fill in the {missingRequired.join(", ")} before confirming. Missing fields cannot be overridden.</Callout>
              <div className="flex justify-end"><Button onClick={() => setOverrideOpen(false)}>Go back and fill them in</Button></div>
            </>
          ) : <>
          {failed.length > 0 && <Callout t="bad"><p className="font-medium">Failed GST checks</p><ul className="mt-1 list-disc pl-4">{failed.map((f: any) => <li key={f.rule_id}>{f.explanation}</li>)}</ul></Callout>}
          {openDups.length > 0 && <Callout t="warn">This invoice may be a duplicate of {openDups.map((d: any) => d.duplicate_of_number).join(", ")}.</Callout>}
          <p className="text-ink-400">Fix the fields if the extraction was wrong. If the invoice itself is wrong and you still need to record it, give a reason. It is stored in the audit history.</p>
          <Field label="Reason for override"><textarea className="field min-h-20" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} /></Field>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setOverrideOpen(false)}>Go back and fix</Button>
            <Button disabled={reason.trim().length < 5} loading={busy === "confirm"} onClick={() => confirm(reason.trim())}>Confirm with override</Button>
          </div>
          </>}
        </div>
      </Modal>
      <Modal open={rejectOpen} onClose={() => setRejectOpen(false)} title="Reject invoice">
        <Field label="Reason"><textarea className="field min-h-20" value={reason} onChange={(e) => setReason(e.target.value)} maxLength={1000} /></Field>
        <div className="mt-4 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setRejectOpen(false)}>Cancel</Button>
          <Button variant="danger" disabled={!reason.trim()} onClick={async () => { await act("reject", { reason: reason.trim() }, "Invoice rejected"); setRejectOpen(false); nav("/app/invoices"); }}>Reject</Button>
        </div>
      </Modal>
      <PaymentModal open={payOpen} onClose={() => setPayOpen(false)} inv={inv} onSaved={setInv} />
    </div>
  );
}

function FieldRow({ label, c, error, children }: { label: string; c?: any; error?: string; children: React.ReactNode }) {
  return (
    <div>
      <div className="mb-1.5 flex items-center justify-between gap-2">
        <span className="text-xs font-medium text-ink-300">{label}</span>
        {c && (c.reviewed_value != null ? <Badge t="blue">corrected</Badge> : <ConfidencePill c={c.confidence_category} value={c.confidence_category !== "n/a" ? Number(c.confidence) : null} />)}
      </div>
      {children}
      {error && <span className="mt-1 block text-xs text-bad">{error}</span>}
    </div>
  );
}

function ExtractionHistory({ rows }: { rows: any[] }) {
  const changed = rows.filter((r) => r.reviewed_value !== null);
  if (!changed.length) return null;
  return (
    <Card>
      <CardTitle sub="Original AI extraction is preserved alongside each human correction.">Correction history</CardTitle>
      <table className="w-full text-sm">
        <thead><tr className="text-left text-[11px] text-ink-500"><th className="pb-2 font-normal">Field</th><th className="font-normal">Extracted</th><th className="font-normal">Corrected to</th><th className="font-normal">Source</th></tr></thead>
        <tbody>{changed.map((r, i) => (
          <tr key={i} className="border-t border-ink-750"><td className="py-2 text-ink-300">{r.field_name}</td><td className="font-mono text-xs text-ink-500 line-through">{r.extracted_value ?? "—"}</td>
            <td className="font-mono text-xs">{r.reviewed_value}</td><td className="text-xs text-ink-500">{r.source}</td></tr>
        ))}</tbody>
      </table>
    </Card>
  );
}

function PaymentModal({ open, onClose, inv, onSaved }: { open: boolean; onClose: () => void; inv: any; onSaved: (d: any) => void }) {
  const toast = useToast();
  const outstanding = inv.payment ? (Number(inv.payment.amount) - Number(inv.payment.amount_paid)).toFixed(2) : "0";
  const [amount, setAmount] = useState(outstanding);
  const [date, setDate] = useState(new Date().toISOString().slice(0, 10));
  const [ref, setRef] = useState("");
  const [busy, setBusy] = useState(false);
  const [key, setKey] = useState(() => crypto.randomUUID());
  useEffect(() => { setAmount(outstanding); }, [outstanding]);
  return (
    <Modal open={open} onClose={onClose} title="Record a payment to the vendor">
      <div className="space-y-3">
        <p className="text-xs text-ink-400">Records a payment you have already made. VyaparAI does not move money.</p>
        <Field label={`Amount (outstanding ${inr(outstanding)})`}><input className="field num" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} /></Field>
        <Field label="Paid on"><input className="field" type="date" value={date} max={new Date().toISOString().slice(0, 10)} onChange={(e) => setDate(e.target.value)} /></Field>
        <Field label="Reference (UTR / cheque no.)"><input className="field" value={ref} onChange={(e) => setRef(e.target.value)} maxLength={120} /></Field>
        <div className="flex justify-end gap-2 pt-1">
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button loading={busy} onClick={async () => {
            setBusy(true);
            try { onSaved(await api(`/invoices/${inv.id}/payments`, { body: { amount, paid_date: date, reference: ref || null }, headers: { "Idempotency-Key": key } })); toast("Payment recorded", "good"); setKey(crypto.randomUUID()); onClose(); }
            catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
          }}>Save payment</Button>
        </div>
      </div>
    </Modal>
  );
}

