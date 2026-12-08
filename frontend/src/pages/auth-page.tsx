import { ArrowRight, Eye, EyeOff, LockKeyhole, Mail, UserRound } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, Navigate, useLocation, useNavigate } from "react-router";
import { Brand } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ApiClientError } from "@/lib/api";
import { useSession } from "@/lib/session";
import "@/auth.css";

export function AuthPage({ mode }: { mode: "login" | "signup" }) {
  const { account, ready, signIn, signUp } = useSession();
  const navigate = useNavigate();
  const location = useLocation();
  const target = (location.state as { from?: string } | null)?.from || "/app";
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!ready) return <div className="route-loading">Checking your session…</div>;
  if (account) return <Navigate to={target} replace />;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    setPending(true);
    setError(null);
    try {
      if (mode === "signup") await signUp(name.trim(), email.trim(), password);
      else await signIn(email.trim(), password);
      navigate(target, { replace: true });
    } catch (cause) {
      setError(cause instanceof ApiClientError ? cause.message : "Could not complete your request.");
    } finally { setPending(false); }
  }

  return <main className="auth-layout">
    <div className="auth-background" aria-hidden="true" />
    <header className="auth-header"><Brand /><Link to="/">Return to site <ArrowRight size={15} /></Link></header>
    <div className="auth-content">
      <section className="auth-story" aria-label="NeuroRoute introduction">
        <span className="auth-kicker">THE INTELLIGENT INFERENCE CONSOLE</span>
        <h1>Every decision,<br /><em>made visible.</em></h1>
        <p>Explore how NeuroRoute plans, routes, evaluates, and improves each inference. Your workspace begins here.</p>
        <div className="auth-orbit" aria-hidden="true"><div className="auth-orbit-core" /><span className="auth-orbit-node auth-node-one" /><span className="auth-orbit-node auth-node-two" /><span className="auth-orbit-node auth-node-three" /></div>
      </section>
      <section className="auth-card" aria-labelledby="auth-title">
        <div className="auth-card-icon"><LockKeyhole size={21} /></div>
        <span className="auth-kicker">SECURE WORKSPACE</span>
        <h2 id="auth-title">{mode === "signup" ? "Create your account" : "Welcome back"}</h2>
        <p>{mode === "signup" ? "Set up your private NeuroRoute workspace." : "Sign in to continue to your dashboard."}</p>
        <form onSubmit={submit} className="auth-form">
          {mode === "signup" && <label><span>Name</span><div className="auth-input"><UserRound size={18} /><Input autoComplete="name" value={name} onChange={(event) => setName(event.target.value)} minLength={2} maxLength={100} required placeholder="Your name" /></div></label>}
          <label><span>Email address</span><div className="auth-input"><Mail size={18} /><Input type="email" autoComplete="email" value={email} onChange={(event) => setEmail(event.target.value)} required placeholder="you@example.com" /></div></label>
          <label><span>Password</span><div className="auth-input"><LockKeyhole size={18} /><Input type={visible ? "text" : "password"} autoComplete={mode === "signup" ? "new-password" : "current-password"} value={password} onChange={(event) => setPassword(event.target.value)} minLength={12} maxLength={128} required placeholder={mode === "signup" ? "At least 12 characters" : "Your password"} /><button type="button" onClick={() => setVisible(!visible)} aria-label={visible ? "Hide password" : "Show password"}>{visible ? <EyeOff size={18} /> : <Eye size={18} />}</button></div></label>
          {error && <p className="form-error" role="alert">{error}</p>}
          <Button type="submit" disabled={pending} className="auth-submit">{pending ? "Please wait…" : mode === "signup" ? "Create account" : "Sign in"}<ArrowRight size={17} /></Button>
        </form>
        <p className="auth-switch">{mode === "signup" ? "Already have an account?" : "New to NeuroRoute?"} <Link to={mode === "signup" ? "/login" : "/signup"} state={location.state}>{mode === "signup" ? "Sign in" : "Create an account"}</Link></p>
      </section>
    </div>
  </main>;
}
