import { ApiClientError, apiBaseUrl, apiRequest } from "@/lib/api";
import { useSession } from "@/lib/session";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ArrowRight, Eye, EyeOff, KeyRound, LockKeyhole } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";

export function ConnectPage({ compact = false }: { compact?: boolean }) {
  const { adminOverride, connect, disconnect } = useSession();
  const navigate = useNavigate();
  const [value, setValue] = useState("");
  const [visible, setVisible] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const candidate = value.trim();
    if (!candidate || pending) return;
    setPending(true);
    setError(null);
    try {
      await apiRequest("/v1/admin/runtime", { key: candidate });
      connect(candidate);
      setValue("");
      navigate("/app/admin", { replace: true });
    } catch (cause) {
      setError(cause instanceof ApiClientError ? cause.message : "Connection could not be verified.");
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="connect-layout">
      {!compact && <div className="page-intro"><div><span className="eyebrow">SECURE ACCESS</span><h1>Administration access.</h1><p>Your account is already connected. Add an administrator API key here only when you need system controls.</p></div></div>}
      <section className="connect-card" aria-labelledby="connection-title">
        <div className="card-icon"><KeyRound size={22} /></div>
        <h2 id="connection-title">API connection</h2>
        <p className="connect-description">The key is checked against an administrator endpoint before this tab connects.</p>
        <div className="endpoint-row"><span>API base</span><code>{apiBaseUrl}</code></div>
        {adminOverride ? (
          <div className="connected-panel"><span className="connected-signal" /><div><strong>Administrator key active</strong><p>The key will be cleared when you refresh or close this tab.</p></div><Button variant="secondary" size="sm" onClick={disconnect}>Disconnect</Button></div>
        ) : (
          <form onSubmit={submit} className="connect-form">
            <label htmlFor="api-key">NeuroRoute API key</label>
            <div className="secret-field"><Input id="api-key" type={visible ? "text" : "password"} autoComplete="off" autoCapitalize="none" spellCheck={false} value={value} onChange={(event) => setValue(event.target.value)} placeholder="Paste your NeuroRoute API key" required /><button type="button" onClick={() => setVisible((current) => !current)} aria-label={visible ? "Hide API key" : "Show API key"}>{visible ? <EyeOff size={18} /> : <Eye size={18} />}</button></div>
            {error && <p className="form-error" role="alert">{error}</p>}
            <Button type="submit" disabled={pending || !value.trim()}>{pending ? "Verifying…" : "Connect"} <ArrowRight size={17} /></Button>
          </form>
        )}
        <div className="security-note"><LockKeyhole size={18} /><p>The administrator key stays in browser memory. Never paste a provider secret here.</p></div>
      </section>
    </div>
  );
}
