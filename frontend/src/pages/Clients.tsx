import { useNavigate } from "react-router-dom";
import { motion } from "motion/react";
import { ArrowRight, Briefcase, Copy, ShieldCheck } from "lucide-react";
import { useAuth } from "../lib/auth";
import { Badge, Button, Callout, Card, CardTitle, EmptyState, PageHeader, useToast } from "../components/ui";

/** CA client workspaces: every client organisation this user can reach through an authorised CA relationship. */
export default function Clients() {
  const { orgs, selectOrg } = useAuth();
  const toast = useToast();
  const nav = useNavigate();
  const clients = orgs.filter((o) => o.access === "ca_client");
  const firms = orgs.filter((o) => o.business_type === "ca_firm");
  return (
    <div>
      <PageHeader eyebrow="CA workspace" title="Client workspaces" sub="Clients appear here once they authorise your firm. Access is scoped and the client can revoke it at any time." />
      {firms.length > 0 && (
        <Card className="mb-5">
          <CardTitle sub="Share this ID with a client. They grant access from their Settings → CA access.">Your firm ID</CardTitle>
          {firms.map((f) => (
            <div key={f.id} className="flex flex-wrap items-center gap-3">
              <span className="text-sm">{f.name}</span>
              <code className="rounded-lg border border-ink-700 bg-ink-850 px-2.5 py-1 font-mono text-xs text-cyan">{f.id}</code>
              <Button size="sm" variant="ghost" icon={<Copy className="size-3.5" />} onClick={() => { navigator.clipboard?.writeText(f.id); toast("Firm ID copied", "good"); }}>Copy</Button>
            </div>
          ))}
        </Card>
      )}
      {clients.length === 0 ? (
        <Card><EmptyState icon={<Briefcase className="size-5" />} title="No client has authorised your firm yet">Ask a client to add your firm ID under Settings → CA access.</EmptyState></Card>
      ) : (
        <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
          {clients.map((c, i) => (
            <motion.div key={c.id} initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: i * 0.04 }}>
              <Card interactive>
                <div className="flex items-start justify-between gap-2">
                  <div><p className="font-medium">{c.name}</p><p className="font-mono text-[11px] text-ink-500">{c.gstin ?? "No GSTIN"}</p></div>
                  <Badge t="blue">{c.role.replace("ca:", "")} access</Badge>
                </div>
                <p className="mt-3 flex items-center gap-1.5 text-xs text-ink-400"><ShieldCheck className="size-3.5" />{c.permissions.length} permissions · {c.permissions.includes("invoice:confirm") ? "can confirm invoices" : "read only"}</p>
                <Button size="sm" className="mt-4" icon={<ArrowRight className="size-3.5" />} onClick={() => { selectOrg(c.id); nav("/app"); }}>Open workspace</Button>
              </Card>
            </motion.div>
          ))}
        </div>
      )}
      <Callout className="mt-5">Everything you do inside a client workspace is recorded in that client's audit history.</Callout>
    </div>
  );
}
