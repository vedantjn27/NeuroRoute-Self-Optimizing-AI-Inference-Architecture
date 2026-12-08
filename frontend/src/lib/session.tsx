import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { apiRequest } from "@/lib/api";

export interface Account { account_id: string; tenant_id: string; email: string; name: string }
interface AuthResponse { account: Account; session_token: string; expires_at: string }
interface SessionValue {
  key: string | null;
  adminKey: string | null;
  account: Account | null;
  ready: boolean;
  adminOverride: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (name: string, email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
  connect: (key: string) => void;
  disconnect: () => void;
}

const STORAGE_KEY = "neuroroute-session";
const SessionContext = createContext<SessionValue | null>(null);
function storedToken(): string | null { try { return sessionStorage.getItem(STORAGE_KEY); } catch { return null; } }
function saveToken(token: string | null) { try { if (token) sessionStorage.setItem(STORAGE_KEY, token); else sessionStorage.removeItem(STORAGE_KEY); } catch { /* In-memory session remains available. */ } }

export function SessionProvider({ children }: { children: ReactNode }) {
  const [token, setToken] = useState<string | null>(storedToken);
  const [account, setAccount] = useState<Account | null>(null);
  const [adminKey, setAdminKey] = useState<string | null>(null);
  const [ready, setReady] = useState(!token);
  useEffect(() => {
    if (!token || account) return;
    let active = true;
    apiRequest<Account>("/v1/auth/me", { key: token })
      .then((result) => { if (active) setAccount(result); })
      .catch(() => { if (active) { saveToken(null); setToken(null); } })
      .finally(() => { if (active) setReady(true); });
    return () => { active = false; };
  }, [token, account]);
  const value = useMemo<SessionValue>(
    () => ({
      key: account ? token : null, adminKey, account, ready, adminOverride: Boolean(adminKey),
      signIn: async (email, password) => {
        const result = await apiRequest<AuthResponse>("/v1/auth/login", { method: "POST", body: { email, password } });
        saveToken(result.session_token); setToken(result.session_token); setAdminKey(null); setAccount(result.account); setReady(true);
      },
      signUp: async (name, email, password) => {
        const result = await apiRequest<AuthResponse>("/v1/auth/signup", { method: "POST", body: { name, email, password } });
        saveToken(result.session_token); setToken(result.session_token); setAdminKey(null); setAccount(result.account); setReady(true);
      },
      signOut: async () => {
        const current = token;
        saveToken(null); setAccount(null); setToken(null); setAdminKey(null); setReady(true);
        if (current) { try { await apiRequest<void>("/v1/auth/logout", { method: "POST", key: current }); } catch { /* Local sign-out has completed. */ } }
      },
      connect: setAdminKey, disconnect: () => setAdminKey(null),
    }),
    [token, account, adminKey, ready],
  );
  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession() {
  const session = useContext(SessionContext);
  if (!session) throw new Error("SessionProvider is missing.");
  return session;
}
