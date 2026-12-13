import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { motion } from "motion/react";
import clsx from "clsx";
import { Briefcase, Building2, Zap } from "lucide-react";
import { api, ApiError, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Button, Callout, Field } from "../components/ui";

const STATES: [string, string][] = [["01", "Jammu & Kashmir"], ["02", "Himachal Pradesh"], ["03", "Punjab"], ["04", "Chandigarh"], ["05", "Uttarakhand"], ["06", "Haryana"],
  ["07", "Delhi"], ["08", "Rajasthan"], ["09", "Uttar Pradesh"], ["10", "Bihar"], ["18", "Assam"], ["19", "West Bengal"], ["20", "Jharkhand"], ["21", "Odisha"],
  ["22", "Chhattisgarh"], ["23", "Madhya Pradesh"], ["24", "Gujarat"], ["27", "Maharashtra"], ["29", "Karnataka"], ["30", "Goa"], ["32", "Kerala"], ["33", "Tamil Nadu"],
  ["36", "Telangana"], ["37", "Andhra Pradesh"]];

export default function Onboarding() {
  const { reload, selectOrg, orgs } = useAuth();
  const nav = useNavigate();
  const [type, setType] = useState<"business" | "ca_firm">("business");
  const [name, setName] = useState("");
  const [gstin, setGstin] = useState("");
  const [state, setState] = useState("27");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setErr(null); setFields({});
    try {
      const body: any = { name, business_type: type };
      if (type === "business") { if (gstin) body.gstin = gstin.toUpperCase().replace(/\s/g, ""); else body.state_code = state; }
      const org = await api<{ id: string }>("/organizations", { body, org: false });
      await reload();
      selectOrg(org.id);
      nav("/app");
    } catch (e) {
      setErr(errorText(e));
      if (e instanceof ApiError) setFields(e.fields);
    } finally { setBusy(false); }
  }

  return (
    <div className="grid min-h-screen place-items-center px-4 py-10">
      <motion.form onSubmit={submit} initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="surface w-full max-w-lg rounded-2xl border border-ink-700 p-7">
        <p className="flex items-center gap-2 text-sm font-semibold"><Zap className="size-4 text-cyan" />VyaparAI</p>
        <h1 className="mt-5 text-xl font-semibold">Set up your workspace</h1>
        <p className="mt-1 text-sm text-ink-400">You can create more organisations later and switch between them.</p>
        <div className="mt-6 grid grid-cols-2 gap-3">
          {([["business", Building2, "Business / MSME", "Track your own purchases, GST and vendors"], ["ca_firm", Briefcase, "CA firm", "Work on clients who authorise your firm"]] as const).map(([v, Icon, t, d]) => (
            <button type="button" key={v} onClick={() => setType(v)} aria-pressed={type === v}
              className={clsx("rounded-xl border p-4 text-left transition", type === v ? "border-cyan/60 bg-cyan/5" : "border-ink-700 hover:border-ink-600")}>
              <Icon className={clsx("size-5", type === v ? "text-cyan" : "text-ink-400")} />
              <p className="mt-2 text-sm font-medium">{t}</p>
              <p className="mt-0.5 text-xs text-ink-400">{d}</p>
            </button>
          ))}
        </div>
        <div className="mt-6 space-y-4">
          {err && <Callout t="bad">{err}</Callout>}
          <Field label={type === "business" ? "Business name" : "Firm name"} error={fields.name}>
            <input className="field" value={name} onChange={(e) => setName(e.target.value)} required maxLength={200} />
          </Field>
          {type === "business" && (
            <>
              <Field label="GSTIN (optional)" error={fields.gstin} hint="Used to decide intra- vs inter-state tax. Format and check digit are verified.">
                <input className="field font-mono uppercase" value={gstin} onChange={(e) => setGstin(e.target.value)} maxLength={15} placeholder="27AAAAA0000A1Z5" />
              </Field>
              {!gstin && (
                <Field label="State">
                  <select className="field" value={state} onChange={(e) => setState(e.target.value)}>
                    {STATES.map(([c, n]) => <option key={c} value={c}>{n} ({c})</option>)}
                  </select>
                </Field>
              )}
            </>
          )}
        </div>
        <div className="mt-6 flex justify-between gap-3">
          {orgs.length > 0 ? <Button type="button" variant="ghost" onClick={() => nav("/app")}>Cancel</Button> : <span />}
          <Button type="submit" loading={busy}>Create workspace</Button>
        </div>
      </motion.form>
    </div>
  );
}
