import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, refreshSession, setAccessToken, setOrgId, setUnauthorizedHandler } from "./api";

export type User = { id: string; name: string; email: string; email_verified: boolean; mfa_enabled: boolean; is_platform_admin: boolean; preferred_language: string };
export type Org = {
  id: string; name: string; gstin: string | null; state_code: string | null; business_type: "business" | "ca_firm";
  settings: Record<string, any>; role: string; access: "member" | "ca_client"; permissions: string[];
};

type AuthState = {
  ready: boolean;
  user: User | null;
  orgs: Org[];
  org: Org | null;
  can: (perm: string) => boolean;
  /** Resolves to an MFA challenge token when a second factor is needed, else null (signed in). */
  login: (email: string, password: string) => Promise<string | null>;
  verifyMfa: (token: string, code: string) => Promise<void>;
  logout: () => Promise<void>;
  selectOrg: (id: string) => void;
  reload: () => Promise<void>;
};

const Ctx = createContext<AuthState | null>(null);
const ORG_KEY = "vy.org"; // only the selected org id is persisted; never tokens

export function AuthProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [orgs, setOrgs] = useState<Org[]>([]);
  const [orgIdState, setOrgIdState] = useState<string | null>(() => {
    try { return localStorage.getItem(ORG_KEY); } catch { return null; }
  });

  const reload = useCallback(async () => {
    const [me, list] = await Promise.all([api<User>("/auth/me", { org: false }), api<Org[]>("/organizations", { org: false })]);
    setUser(me);
    setOrgs(list);
    setOrgIdState((cur) => {
      const next = list.find((o) => o.id === cur)?.id ?? list[0]?.id ?? null;
      setOrgId(next);
      return next;
    });
  }, []);

  const clear = useCallback(() => {
    setAccessToken(null);
    setOrgId(null);
    setUser(null);
    setOrgs([]);
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(clear);
    (async () => {
      if (await refreshSession()) {
        try { await reload(); } catch { clear(); }
      }
      setReady(true);
    })();
  }, [reload, clear]);

  const login = useCallback(async (email: string, password: string) => {
    const r = await api<{ access_token?: string; mfa_required?: boolean; mfa_token?: string }>("/auth/login", { body: { email, password }, org: false });
    if (r.mfa_required && r.mfa_token) return r.mfa_token;
    setAccessToken(r.access_token!);
    await reload();
    return null;
  }, [reload]);

  const verifyMfa = useCallback(async (token: string, code: string) => {
    const r = await api<{ access_token: string }>("/auth/mfa/verify", { body: { mfa_token: token, code }, org: false });
    setAccessToken(r.access_token);
    await reload();
  }, [reload]);

  const logout = useCallback(async () => {
    try { await api("/auth/logout", { method: "POST", org: false }); } finally { clear(); }
  }, [clear]);

  const selectOrg = useCallback((id: string) => {
    setOrgId(id);
    setOrgIdState(id);
    try { localStorage.setItem(ORG_KEY, id); } catch { /* storage unavailable */ }
  }, []);

  const org = useMemo(() => orgs.find((o) => o.id === orgIdState) ?? null, [orgs, orgIdState]);
  const can = useCallback((p: string) => !!org?.permissions.includes(p), [org]);

  return <Ctx.Provider value={{ ready, user, orgs, org, can, login, verifyMfa, logout, selectOrg, reload }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside provider");
  return c;
}
