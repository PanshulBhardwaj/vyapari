import { useEffect, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { motion } from "motion/react";
import { Zap } from "lucide-react";
import { api, ApiError, errorText } from "../lib/api";
import { useAuth } from "../lib/auth";
import { Button, Callout, Field } from "../components/ui";

type Mode = "login" | "register" | "forgot" | "reset" | "verify";

export default function Auth({ mode }: { mode: Mode }) {
  const { login, verifyMfa, user, orgs, ready } = useAuth();
  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [code, setCode] = useState("");
  const nav = useNavigate();
  const loc = useLocation() as { state?: { from?: string } };
  const [params] = useSearchParams();
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string>>({});
  const [done, setDone] = useState<string | null>(null);
  const token = params.get("token") ?? "";

  useEffect(() => {
    if (mode === "login" && ready && user) nav(orgs.length ? loc.state?.from ?? "/app" : "/onboarding", { replace: true });
  }, [mode, ready, user, orgs.length, nav, loc.state]);

  useEffect(() => {
    if (mode === "verify" && token) {
      api("/auth/verify-email", { body: { token }, org: false }).then(() => setDone("Your email is verified. You can sign in."))
        .catch((e) => setErr(errorText(e)));
    }
  }, [mode, token]);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setErr(null); setFields({});
    try {
      if (mode === "login" && mfaToken) {
        await verifyMfa(mfaToken, code.trim());
      } else if (mode === "login") {
        const challenge = await login(email, password);
        if (challenge) { setMfaToken(challenge); setPassword(""); }
      } else if (mode === "register") {
        await api("/auth/register", { body: { name, email, password }, org: false });
        await login(email, password);
        nav("/onboarding");
      } else if (mode === "forgot") {
        const r = await api<{ message: string }>("/auth/forgot-password", { body: { email }, org: false });
        setDone(r.message);
      } else if (mode === "reset") {
        await api("/auth/reset-password", { body: { token, new_password: password }, org: false });
        setDone("Password updated. All other sessions were signed out.");
      }
    } catch (e) {
      setErr(errorText(e));
      if (e instanceof ApiError) setFields(e.fields);
      if (e instanceof ApiError && mfaToken && e.message.startsWith("Sign-in expired")) { setMfaToken(null); setCode(""); }
    } finally {
      setBusy(false);
    }
  }

  const titles: Record<Mode, [string, string]> = {
    login: mfaToken ? ["Two-factor sign-in", "Open your authenticator app and enter the 6-digit code for VyaparAI."] : ["Welcome back", "Sign in to your VyaparAI workspace."],
    register: ["Create your account", "You'll set up your business or CA firm next."],
    forgot: ["Reset your password", "We'll email you a link that works for 30 minutes."],
    reset: ["Choose a new password", "At least 10 characters."],
    verify: ["Verify email", ""],
  };

  return (
    <div className="grid min-h-screen place-items-center px-4 py-10">
      <div aria-hidden className="pointer-events-none fixed inset-0 bg-[radial-gradient(50%_40%_at_50%_0%,rgb(34_211_238/0.1),transparent)]" />
      <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="surface relative w-full max-w-sm rounded-2xl border border-ink-700 p-7">
        <Link to="/" className="mb-6 flex items-center gap-2 text-sm font-semibold"><Zap className="size-4 text-cyan" />VyaparAI</Link>
        <h1 className="text-xl font-semibold">{titles[mode][0]}</h1>
        <p className="mt-1 text-sm text-ink-400">{titles[mode][1]}</p>
        {done ? (
          <div className="mt-6 space-y-4"><Callout t="good">{done}</Callout><Link to="/login" className="block text-center text-sm text-cyan">Go to sign in</Link></div>
        ) : mode === "verify" ? (
          <div className="mt-6">{err ? <Callout t="bad">{err}</Callout> : <p className="text-sm text-ink-400">Verifying…</p>}</div>
        ) : mode === "login" && mfaToken ? (
          <form onSubmit={submit} className="mt-6 space-y-4" noValidate>
            {err && <Callout t="bad">{err}</Callout>}
            <Field label="Code from your authenticator app" hint="Lost your phone? Enter one of your recovery codes instead.">
              <input className="field font-mono tracking-[0.3em]" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code"
                inputMode="text" autoFocus maxLength={20} aria-label="Two-factor code" />
            </Field>
            <Button type="submit" loading={busy} className="w-full" disabled={code.trim().length < 6}>Verify</Button>
            <button type="button" className="w-full text-xs text-ink-400 hover:text-cyan" onClick={() => { setMfaToken(null); setCode(""); setErr(null); }}>Use a different account</button>
          </form>
        ) : (
          <form onSubmit={submit} className="mt-6 space-y-4" noValidate>
            {err && <Callout t="bad">{err}</Callout>}
            {mode === "register" && (
              <Field label="Your name" error={fields.name}><input className="field" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" required maxLength={120} /></Field>
            )}
            {mode !== "reset" && (
              <Field label="Email" error={fields.email}><input className="field" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" required /></Field>
            )}
            {mode !== "forgot" && (
              <Field label={mode === "reset" ? "New password" : "Password"} error={fields.password ?? fields.new_password} hint={mode !== "login" ? "At least 10 characters" : undefined}>
                <input className="field" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete={mode === "login" ? "current-password" : "new-password"} required minLength={mode === "login" ? 1 : 10} />
              </Field>
            )}
            <Button type="submit" loading={busy} className="w-full">
              {{ login: "Sign in", register: "Create account", forgot: "Send reset link", reset: "Update password", verify: "" }[mode]}
            </Button>
          </form>
        )}
        <div className="mt-6 flex justify-between text-xs text-ink-400">
          {mode === "login" ? (<><Link to="/register" className="hover:text-cyan">Create account</Link><Link to="/forgot-password" className="hover:text-cyan">Forgot password?</Link></>)
            : <Link to="/login" className="hover:text-cyan">Back to sign in</Link>}
        </div>
      </motion.div>
    </div>
  );
}
