import { useEffect, useState } from "react";
import { Laptop, ScrollText, Trash2, UserPlus } from "lucide-react";
import { api, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { useApi } from "../lib/useApi";
import { fmtDateTime, relTime, titleCase } from "../lib/format";
import { Badge, Button, Callout, Card, CardTitle, EmptyState, ErrorState, Field, PageHeader, Skeleton, StatusBadge, useToast } from "../components/ui";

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
      </div>
    </div>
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
            <thead className="bg-ink-850/70 text-left text-xs text-ink-400"><tr><th className="px-4 py-3 font-normal">When</th><th className="font-normal">Who</th><th className="font-normal">Action</th><th className="font-normal">Details</th><th className="px-4 font-normal">IP</th></tr></thead>
            <tbody>{data.map((a) => (
              <tr key={a.id} className="border-t border-ink-750 align-top">
                <td className="whitespace-nowrap px-4 py-2.5 text-xs text-ink-400">{fmtDateTime(a.created_at)}</td>
                <td className="py-2.5 text-ink-200">{a.user ?? "system"}</td>
                <td className="py-2.5"><code className="font-mono text-xs text-cyan">{a.action}</code></td>
                <td className="max-w-md truncate py-2.5 font-mono text-[11px] text-ink-400" title={JSON.stringify(a.details)}>{Object.keys(a.details ?? {}).length ? JSON.stringify(a.details) : "—"}</td>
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
