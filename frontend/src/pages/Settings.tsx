import { useEffect, useState } from "react";
import { Download, KeyRound, Laptop, ScrollText, ShieldCheck, Trash2, UserPlus } from "lucide-react";
import QRCode from "qrcode";
import { useNavigate } from "react-router-dom";
import { api, downloadFile, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { fmtDateTime, relTime, titleCase } from "../lib/format";
import { Badge, Button, Callout, Card, CardTitle, EmptyState, ErrorState, Field, Modal, PageHeader, Skeleton, StatusBadge, useToast } from "../components/ui";

export default function Settings({ view }: { view: "org" | "profile" | "audit" }) {
  if (view === "profile") return <Profile />;
  if (view === "audit") return <Audit />;
  return <OrgSettings />;
}

function OrgSettings() {
  const { org, can, reload } = useAuth();
  const toast = useToast();
  const [name, setName] = useState(org?.name ?? "");
  const [opening, setOpening] = useState(String(org?.settings?.opening_cash_balance ?? ""));
  const [busy, setBusy] = useState(false);
  useEffect(() => { setName(org?.name ?? ""); setOpening(String(org?.settings?.opening_cash_balance ?? "")); }, [org]);
  const manage = can("settings:manage") && org?.access === "member";
  const save = async () => {
    setBusy(true);
    try {
      await api(`/organizations/${org!.id}`, { method: "PATCH", org: false, body: { name, settings: { opening_cash_balance: opening === "" ? null : Number(opening) } } });
      await reload(); toast("Settings saved", "good");
    } catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
  };
  return (
    <div>
      <PageHeader eyebrow="Settings" title="Organisation settings" sub={org?.access === "ca_client" ? "You are viewing a client through CA access. Settings are managed by the client." : undefined} />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardTitle>Organisation</CardTitle>
          <div className="space-y-4">
            <Field label="Name"><input className="field" value={name} disabled={!manage} onChange={(e) => setName(e.target.value)} maxLength={200} /></Field>
            <div className="grid grid-cols-2 gap-4">
              <Field label="GSTIN"><input className="field font-mono" value={org?.gstin ?? "—"} disabled /></Field>
              <Field label="Type"><input className="field" value={org?.business_type === "ca_firm" ? "CA firm" : "Business"} disabled /></Field>
            </div>
            {org?.business_type === "business" && (
              <Field label="Opening cash balance (₹)" hint="Used for the estimated cash position on the dashboard. Leave empty to hide it.">
                <input className="field num" inputMode="decimal" value={opening} disabled={!manage} onChange={(e) => setOpening(e.target.value.replace(/[^\d.]/g, ""))} />
              </Field>
            )}
            {manage && <Button loading={busy} onClick={save}>Save</Button>}
          </div>
        </Card>
        {can("members:read") && org?.access === "member" && <Members />}
        {org?.business_type === "business" && org?.access === "member" && can("ca:manage") && <CAAccess />}
        {org?.business_type === "business" && manage && <TallySettings />}
        {manage && <DataPrivacy />}
      </div>
    </div>
  );
}

function Members() {
  const { org, can } = useAuth();
  const toast = useToast();
  const { data, error, reload } = useApi<any[]>(`/organizations/${org!.id}/members`);
  const [email, setEmail] = useState("");
  const isCA = org?.business_type === "ca_firm";
  const [role, setRole] = useState(isCA ? "ca_staff" : "employee");
  const roles = isCA ? ["ca_staff", "ca_admin"] : ["employee", "client_reviewer", "org_admin"];
  const add = async () => {
    try { await api(`/organizations/${org!.id}/members`, { body: { email, role }, org: false }); setEmail(""); reload(); toast("Member added", "good"); }
    catch (e) { toast(errorText(e), "bad"); }
  };
  const update = async (id: string, body: any) => {
    try { await api(`/organizations/${org!.id}/members/${id}`, { method: "PATCH", body, org: false }); reload(); } catch (e) { toast(errorText(e), "bad"); }
  };
  return (
    <Card>
      <CardTitle sub="Roles are enforced on the server for every request.">Members</CardTitle>
      {error && <ErrorState message={error} />}
      <ul className="space-y-1">
        {data?.map((m) => (
          <li key={m.id} className="flex flex-wrap items-center gap-2 rounded-lg px-2 py-2 hover:bg-ink-750/50">
            <span className="min-w-0 flex-1"><span className="block truncate text-sm">{m.name}</span><span className="block truncate text-xs text-ink-500">{m.email}</span></span>
            {can("members:manage") && m.role !== "org_owner" ? (
              <select className="field !w-auto !py-1 text-xs" value={m.role} onChange={(e) => update(m.id, { role: e.target.value })} aria-label={`Role for ${m.name}`}>
                {roles.map((r) => <option key={r} value={r}>{titleCase(r)}</option>)}
              </select>
            ) : <Badge>{titleCase(m.role)}</Badge>}
            {m.status !== "active" && <StatusBadge s={m.status} />}
            {can("members:manage") && m.role !== "org_owner" && (
              <Button size="sm" variant="ghost" onClick={() => update(m.id, { status: m.status === "active" ? "disabled" : "active" })}>{m.status === "active" ? "Disable" : "Enable"}</Button>
            )}
          </li>
        ))}
      </ul>
      {can("members:manage") && (
        <div className="mt-4 flex flex-wrap gap-2 border-t border-ink-700 pt-4">
          <input className="field flex-1" type="email" placeholder="colleague@company.com" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="Member email" />
          <select className="field !w-auto" value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role">{roles.map((r) => <option key={r} value={r}>{titleCase(r)}</option>)}</select>
          <Button icon={<UserPlus className="size-4" />} disabled={!email} onClick={add}>Add</Button>
          <p className="w-full text-xs text-ink-500">They need a VyaparAI account with this email first.</p>
        </div>
      )}
    </Card>
  );
}

function CAAccess() {
  const { org } = useAuth();
  const toast = useToast();
  const { data, reload } = useApi<any[]>(`/organizations/${org!.id}/ca-relationships`);
  const [firm, setFirm] = useState("");
  const [scope, setScope] = useState("review");
  const grant = async () => {
    try { await api(`/organizations/${org!.id}/ca-relationships`, { body: { ca_organization_id: firm.trim(), permission_scope: scope }, org: false }); setFirm(""); reload(); toast("CA firm authorised", "good"); }
    catch (e) { toast(errorText(e), "bad"); }
  };
  const revoke = async (id: string) => {
    try { await api(`/organizations/${org!.id}/ca-relationships/${id}`, { method: "DELETE", org: false }); reload(); toast("Access revoked", "good"); } catch (e) { toast(errorText(e), "bad"); }
  };
  return (
    <Card className="lg:col-span-2">
      <CardTitle sub="Your CA can only see this organisation after you authorise their firm. You can revoke it at any time.">CA access</CardTitle>
      <ul className="space-y-1">
        {data?.length === 0 && <li className="py-3 text-sm text-ink-400">No CA firm has access.</li>}
        {data?.map((r) => (
          <li key={r.id} className="flex flex-wrap items-center gap-3 rounded-lg px-2 py-2 hover:bg-ink-750/50">
            <span className="flex-1 text-sm">{r.ca_name}</span><Badge t="blue">{r.permission_scope}</Badge>
            <Badge t={r.authorisation_status === "active" ? "good" : "muted"}>{r.authorisation_status}</Badge>
            <span className="text-xs text-ink-500">{r.revoked_at ? `revoked ${relTime(r.revoked_at)}` : `since ${fmtDateTime(r.created_at)}`}</span>
            {r.authorisation_status === "active" && <Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => revoke(r.id)}>Revoke</Button>}
          </li>
        ))}
      </ul>
      <div className="mt-4 flex flex-wrap gap-2 border-t border-ink-700 pt-4">
        <input className="field flex-1 font-mono" placeholder="CA firm ID" value={firm} onChange={(e) => setFirm(e.target.value)} aria-label="CA firm ID" />
        <select className="field !w-auto" value={scope} onChange={(e) => setScope(e.target.value)} aria-label="Access scope">
          <option value="read">Read only</option><option value="review">Review & confirm</option><option value="full">Full (incl. payments)</option>
        </select>
        <Button disabled={!firm.trim()} onClick={grant}>Authorise</Button>
      </div>
    </Card>
  );
}

function Profile() {
  const { user, reload } = useAuth();
  const toast = useToast();
  const [name, setName] = useState(user?.name ?? "");
  const [lang, setLang] = useState(user?.preferred_language ?? "en");
  const [cur, setCur] = useState("");
  const [pw, setPw] = useState("");
  const { data: sessions, reload: reloadSessions } = useApi<any[]>("/security/sessions");
  return (
    <div>
      <PageHeader eyebrow="Account" title="Profile & security" />
      <div className="grid gap-5 lg:grid-cols-2">
        <Card>
          <CardTitle>Profile</CardTitle>
          <div className="space-y-4">
            <Field label="Name"><input className="field" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} /></Field>
            <Field label="Email"><input className="field" value={user?.email} disabled /></Field>
            {!user?.email_verified && <Callout t="warn">Email not verified. <button className="text-cyan underline" onClick={async () => { await api("/auth/resend-verification", { method: "POST", org: false }); toast("Verification email sent", "good"); }}>Resend link</button></Callout>}
            <Field label="Assistant language"><select className="field" value={lang} onChange={(e) => setLang(e.target.value)}><option value="en">English</option><option value="hinglish">Hinglish</option><option value="hi">हिन्दी</option></select></Field>
            <Button onClick={async () => { try { await api("/auth/me", { method: "PATCH", body: { name, preferred_language: lang }, org: false }); await reload(); toast("Profile saved", "good"); } catch (e) { toast(errorText(e), "bad"); } }}>Save profile</Button>
          </div>
        </Card>
        <Card>
          <CardTitle>Change password</CardTitle>
          <div className="space-y-4">
            <Field label="Current password"><input className="field" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></Field>
            <Field label="New password" hint="At least 10 characters"><input className="field" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
            <Button disabled={!cur || pw.length < 10} onClick={async () => { try { await api("/auth/change-password", { body: { current_password: cur, new_password: pw }, org: false }); setCur(""); setPw(""); toast("Password changed", "good"); } catch (e) { toast(errorText(e), "bad"); } }}>Update password</Button>
          </div>
        </Card>
        <TwoFactor />
        <Card className="lg:col-span-2">
          <CardTitle sub="Signed-in browsers. Revoke any you don't recognise.">Active sessions</CardTitle>
          <ul className="space-y-1">
            {sessions?.map((s) => (
              <li key={s.id} className="flex flex-wrap items-center gap-3 rounded-lg px-2 py-2 hover:bg-ink-750/50">
                <Laptop className="size-4 text-ink-400" />
                <span className="min-w-0 flex-1"><span className="block truncate text-sm">{s.user_agent || "Unknown device"}</span><span className="text-xs text-ink-500">{s.ip_address} · signed in {fmtDateTime(s.created_at)}</span></span>
                {s.current ? <Badge t="good">this browser</Badge> : <Button size="sm" variant="ghost" onClick={async () => { await api(`/security/sessions/${s.id}`, { method: "DELETE", org: false }); reloadSessions(); }}>Revoke</Button>}
              </li>
            ))}
          </ul>
        </Card>
        <DeleteAccount />
      </div>
    </div>
  );
}

function TwoFactor() {
  const { user, reload } = useAuth();
  const toast = useToast();
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(null);
  const [code, setCode] = useState("");
  const [codes, setCodes] = useState<string[] | null>(null);
  const [pw, setPw] = useState("");
  const [busy, setBusy] = useState(false);
  const start = async () => {
    setBusy(true);
    try {
      const r = await api<{ secret: string; otpauth_uri: string }>("/auth/mfa/setup", { method: "POST", org: false });
      setSetup({ secret: r.secret, qr: await QRCode.toDataURL(r.otpauth_uri, { margin: 1, width: 200 }) });
    } catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
  };
  const enable = async () => {
    setBusy(true);
    try {
      const r = await api<{ recovery_codes: string[] }>("/auth/mfa/enable", { body: { code: code.trim() }, org: false });
      setCodes(r.recovery_codes); setSetup(null); setCode(""); await reload();
    } catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
  };
  const disable = async () => {
    setBusy(true);
    try { await api("/auth/mfa/disable", { body: { password: pw, code: code.trim() }, org: false }); setPw(""); setCode(""); await reload(); toast("Two-factor sign-in turned off", "info"); }
    catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
  };
  const regenerate = async () => {
    setBusy(true);
    try { const r = await api<{ recovery_codes: string[] }>("/auth/mfa/recovery-codes", { body: { code: code.trim() }, org: false }); setCodes(r.recovery_codes); setCode(""); }
    catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
  };
  const saveCodes = () => {
    const blob = new Blob([`VyaparAI recovery codes for ${user?.email}\nEach code works once.\n\n${codes?.join("\n")}\n`], { type: "text/plain" });
    const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = "vyaparai-recovery-codes.txt"; a.click();
  };
  return (
    <Card className="lg:col-span-2">
      <CardTitle sub="A code from an authenticator app (Google Authenticator, Microsoft Authenticator, Authy) is needed at every sign-in."
        action={user?.mfa_enabled ? <Badge t="good"><ShieldCheck className="size-3" />On</Badge> : <Badge>Off</Badge>}>Two-factor sign-in</CardTitle>
      {codes && (
        <Callout t="warn" className="mb-4">
          <p className="font-medium">Save these recovery codes now. They are shown only once, and each works once if you lose your phone.</p>
          <div className="mt-2 grid grid-cols-2 gap-x-6 gap-y-1 whitespace-nowrap font-mono text-sm sm:grid-cols-5">{codes.map((c) => <span key={c}>{c}</span>)}</div>
          <div className="mt-3 flex gap-2"><Button size="sm" variant="outline" icon={<Download className="size-3.5" />} onClick={saveCodes}>Download</Button>
            <Button size="sm" variant="ghost" onClick={() => setCodes(null)}>I have saved them</Button></div>
        </Callout>
      )}
      {!user?.mfa_enabled && !setup && <Button icon={<KeyRound className="size-4" />} loading={busy} onClick={start}>Set up two-factor sign-in</Button>}
      {setup && (
        <div className="grid gap-5 sm:grid-cols-[200px_1fr]">
          <img src={setup.qr} alt="QR code to add VyaparAI to your authenticator app" className="rounded-xl bg-white p-2" width={200} height={200} />
          <div className="space-y-3">
            <p className="text-sm text-ink-300">1. Scan the QR code with your authenticator app, or type this key:</p>
            <code className="block break-all rounded-lg border border-ink-700 bg-ink-850 px-3 py-2 font-mono text-sm text-cyan">{setup.secret}</code>
            <Field label="2. Enter the 6-digit code it shows"><input className="field font-mono tracking-[0.3em]" inputMode="numeric" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" /></Field>
            <div className="flex gap-2"><Button disabled={code.trim().length !== 6} loading={busy} onClick={enable}>Turn on</Button><Button variant="ghost" onClick={() => setSetup(null)}>Cancel</Button></div>
          </div>
        </div>
      )}
      {user?.mfa_enabled && (
        <div className="grid gap-4 sm:grid-cols-3">
          <Field label="Current code (or a recovery code)"><input className="field font-mono" maxLength={20} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" /></Field>
          <Field label="Password (only to turn off)"><input className="field" type="password" value={pw} onChange={(e) => setPw(e.target.value)} autoComplete="current-password" /></Field>
          <div className="flex items-end gap-2">
            <Button variant="outline" disabled={code.trim().length !== 6} loading={busy} onClick={regenerate}>New recovery codes</Button>
            <Button variant="danger" disabled={!pw || code.trim().length < 6} loading={busy} onClick={disable}>Turn off</Button>
          </div>
        </div>
      )}
    </Card>
  );
}

function DeleteAccount() {
  const { logout } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const [open, setOpen] = useState(false);
  const [pw, setPw] = useState("");
  const [typed, setTyped] = useState("");
  return (
    <Card className="border-bad/20 lg:col-span-2">
      <CardTitle sub="Removes your name, email and sign-in. Invoices you uploaded stay with the organisation, credited to “Deleted user”.">Delete account</CardTitle>
      <Button variant="danger" icon={<Trash2 className="size-4" />} onClick={() => setOpen(true)}>Delete my account</Button>
      <Modal open={open} onClose={() => setOpen(false)} title="Delete your account?">
        <div className="space-y-3">
          <Callout t="bad">This cannot be undone. If you are the only owner of an organisation, delete it or add another owner first.</Callout>
          <Field label="Password"><input className="field" type="password" value={pw} onChange={(e) => setPw(e.target.value)} /></Field>
          <Field label="Type DELETE to confirm"><input className="field" value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>
          <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="danger" disabled={typed !== "DELETE" || !pw} onClick={async () => {
              try { await api("/auth/me", { method: "DELETE", body: { password: pw, confirm: "DELETE" }, org: false }); await logout().catch(() => {}); nav("/"); }
              catch (e) { toast(errorText(e), "bad"); }
            }}>Delete account</Button></div>
        </div>
      </Modal>
    </Card>
  );
}

const TALLY_FIELDS: [string, string, string][] = [
  ["tally_purchase_ledger", "Purchase ledger", "Purchase"], ["tally_cgst_ledger", "CGST ledger", "Input CGST"], ["tally_sgst_ledger", "SGST ledger", "Input SGST"],
  ["tally_igst_ledger", "IGST ledger", "Input IGST"], ["tally_cess_ledger", "Cess ledger", "Input Cess"], ["tally_round_off_ledger", "Round-off ledger", "Round Off"],
];

function TallySettings() {
  const { org, reload } = useAuth();
  const toast = useToast();
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(TALLY_FIELDS.map(([k]) => [k, org?.settings?.[k] ?? ""])));
  return (
    <Card className="lg:col-span-2">
      <CardTitle sub="Names of the ledgers in your Tally company. Vendor ledgers use the vendor name and must exist under Sundry Creditors.">Tally export</CardTitle>
      <div className="grid gap-4 sm:grid-cols-3">
        {TALLY_FIELDS.map(([k, label, def]) => (
          <Field key={k} label={label}><input className="field" placeholder={def} maxLength={100} value={vals[k]} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} /></Field>
        ))}
      </div>
      <Button className="mt-4" onClick={async () => {
        try {
          const settings = Object.fromEntries(Object.entries(vals).map(([k, v]) => [k, v.trim() || null]));
          await api(`/organizations/${org!.id}`, { method: "PATCH", body: { settings }, org: false }); await reload(); toast("Tally ledgers saved", "good");
        } catch (e) { toast(errorText(e), "bad"); }
      }}>Save ledgers</Button>
    </Card>
  );
}

function DataPrivacy() {
  const { org, reload, orgs, selectOrg } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const [months, setMonths] = useState<string>(String(org?.settings?.document_retention_months ?? ""));
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Card className="lg:col-span-2">
      <CardTitle sub="Designed with India’s Digital Personal Data Protection Act in mind. Get legal advice before commercial use.">Data and privacy</CardTitle>
      <div className="grid gap-5 lg:grid-cols-3">
        <div className="space-y-2">
          <Field label="Keep uploaded invoice files for" hint="Older files are deleted daily. The extracted invoice data stays, as accounting records must.">
            <select className="field" value={months} onChange={(e) => setMonths(e.target.value)}>
              <option value="">Forever</option>
              {[12, 24, 36, 60, 72, 96].map((m) => <option key={m} value={m}>{m / 12} year{m > 12 ? "s" : ""}</option>)}
            </select>
          </Field>
          <Button size="sm" onClick={async () => {
            try { await api(`/organizations/${org!.id}`, { method: "PATCH", body: { settings: { document_retention_months: months ? Number(months) : null } }, org: false }); await reload(); toast("Retention saved", "good"); }
            catch (e) { toast(errorText(e), "bad"); }
          }}>Save retention</Button>
        </div>
        <div className="space-y-2">
          <p className="text-xs font-medium text-ink-300">Export everything</p>
          <p className="text-xs text-ink-500">A zip with every record as JSON plus the original files.</p>
          <Button size="sm" variant="outline" icon={<Download className="size-3.5" />} loading={busy} onClick={async () => {
            setBusy(true);
            try { await downloadFile(`/organizations/${org!.id}/export`, "vyaparai-export.zip"); } catch (e) { toast(errorText(e), "bad"); } finally { setBusy(false); }
          }}>Download export</Button>
        </div>
        {(org?.role === "org_owner" || org?.role === "ca_admin") && (
          <div className="space-y-2">
            <p className="text-xs font-medium text-ink-300">Delete this organisation</p>
            <p className="text-xs text-ink-500">Deletes all invoices, vendors and stored files for everyone.</p>
            <Button size="sm" variant="danger" icon={<Trash2 className="size-3.5" />} onClick={() => setOpen(true)}>Delete organisation</Button>
          </div>
        )}
      </div>
      <Modal open={open} onClose={() => setOpen(false)} title={`Delete ${org?.name}?`}>
        <div className="space-y-3">
          <Callout t="bad">This permanently deletes every invoice, vendor, reconciliation and stored file in this organisation. Download an export first if you may need them.</Callout>
          <Field label="Type the organisation name to confirm"><input className="field" value={typed} onChange={(e) => setTyped(e.target.value)} /></Field>
          <div className="flex justify-end gap-2"><Button variant="ghost" onClick={() => setOpen(false)}>Cancel</Button>
            <Button variant="danger" disabled={typed !== org?.name} onClick={async () => {
              try {
                await api(`/organizations/${org!.id}`, { method: "DELETE", body: { confirm_name: typed }, org: false });
                const next = orgs.find((o) => o.id !== org!.id);
                if (next) selectOrg(next.id);
                await reload(); setOpen(false); nav(next ? "/app" : "/onboarding");
              } catch (e) { toast(errorText(e), "bad"); }
            }}>Delete permanently</Button></div>
        </div>
      </Modal>
    </Card>
  );
}

function Audit() {
  const [action, setAction] = useState("");
  const [page, setPage] = useState(1);
  const { data, error, loading, reload } = useApi<any[]>(`/audit-logs?page=${page}&page_size=50${action ? `&action=${action}` : ""}`);
  return (
    <div>
      <PageHeader eyebrow="Security" title="Audit history" sub="Append-only record of important actions. The database rejects edits and deletions." />
      <div className="mb-4"><select className="field !w-auto" value={action} onChange={(e) => { setAction(e.target.value); setPage(1); }} aria-label="Filter actions">
        <option value="">All actions</option><option value="invoice">Invoices</option><option value="gst">GST</option><option value="member">Members</option><option value="ca">CA access</option><option value="payment">Payments</option><option value="org">Organisation</option>
      </select></div>
      {error ? <ErrorState message={error} onRetry={reload} /> : loading && !data ? <Skeleton className="h-96" /> : !data?.length ? (
        <Card><EmptyState icon={<ScrollText className="size-5" />} title="No audit entries" /></Card>
      ) : (
        <Card className="!p-0 overflow-x-auto">
          <table className="w-full min-w-[760px] text-sm">
            <thead className="bg-ink-850/70 text-left text-xs text-ink-400"><tr><th className="px-4 py-3 font-normal">When</th><th className="px-3 font-normal">Who</th><th className="px-3 font-normal">Action</th><th className="px-3 font-normal">Details</th><th className="px-4 font-normal">IP</th></tr></thead>
            <tbody>{data.map((a) => (
              <tr key={a.id} className="border-t border-ink-750 align-top">
                <td className="whitespace-nowrap px-4 py-2.5 text-xs text-ink-400">{fmtDateTime(a.created_at)}</td>
                <td className="whitespace-nowrap px-3 py-2.5 text-ink-200">{a.user ?? "system"}</td>
                <td className="whitespace-nowrap px-3 py-2.5"><code className="font-mono text-xs text-cyan">{a.action}</code></td>
                <td className="max-w-md truncate px-3 py-2.5 font-mono text-[11px] text-ink-400" title={JSON.stringify(a.details)}>{Object.keys(a.details ?? {}).length ? JSON.stringify(a.details) : "—"}</td>
                <td className="px-4 py-2.5 font-mono text-[11px] text-ink-500">{a.ip_address}</td>
              </tr>
            ))}</tbody>
          </table>
          <div className="flex justify-end gap-2 border-t border-ink-750 px-4 py-3">
            <Button size="sm" variant="outline" disabled={page <= 1} onClick={() => setPage(page - 1)}>Newer</Button>
            <Button size="sm" variant="outline" disabled={data.length < 50} onClick={() => setPage(page + 1)}>Older</Button>
          </div>
        </Card>
      )}
    </div>
  );
}
