import { useEffect, useRef, useState } from "react";
import { BookMarked, Bot, KeyRound, ScrollText, ShieldCheck } from "lucide-react";
import { api, setToken, type AuthConfig, type User } from "../api";

function GoogleMark() {
  return (
    <svg width="16" height="16" viewBox="0 0 48 48" aria-hidden="true">
      <path fill="#EA4335" d="M24 9.5c3.5 0 6.6 1.2 9.1 3.6l6.8-6.8C35.8 2.4 30.3 0 24 0 14.6 0 6.5 5.4 2.6 13.2l7.9 6.1C12.4 13.6 17.7 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.1 24.5c0-1.6-.1-3.1-.4-4.5H24v9h12.4c-.5 2.9-2.2 5.3-4.6 6.9l7.1 5.5c4.3-3.9 7.2-9.7 7.2-16.9z" />
      <path fill="#FBBC05" d="M10.5 28.7c-.5-1.4-.8-2.9-.8-4.7s.3-3.2.8-4.7l-7.9-6.1C.9 16.5 0 20.1 0 24s.9 7.5 2.6 10.8l7.9-6.1z" />
      <path fill="#34A853" d="M24 48c6.5 0 11.9-2.1 15.9-5.8l-7.1-5.5c-2 1.4-4.6 2.3-8.8 2.3-6.3 0-11.6-4.1-13.5-9.8l-7.9 6.1C6.5 42.6 14.6 48 24 48z" />
    </svg>
  );
}

const POINTS = [
  { icon: ScrollText, title: "Shared memory for your agents", text: "Session summaries your whole team's agents can search before they re-investigate." },
  { icon: ShieldCheck, title: "You decide who sees what", text: "Private by default. Share with people or groups, revoke any time." },
  { icon: Bot, title: "Works inside Claude Code", text: "An MCP server and a /kb-publish command. No copy-pasting." },
];

export function AuthPage({ onLogin }: { onLogin: (u: User) => void }) {
  const [cfg, setCfg] = useState<AuthConfig | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const handled = useRef(false);

  useEffect(() => {
    api<AuthConfig>("/auth/config").then(setCfg).catch(() => setCfg({ password: true, oidc: null }));
  }, []);

  // Returning from the identity provider: "#/auth?code=..." or "#/auth?error=..."
  useEffect(() => {
    if (handled.current || !location.hash.startsWith("#/auth?")) return;
    handled.current = true;
    const q = new URLSearchParams(location.hash.slice("#/auth?".length));
    history.replaceState(null, "", location.pathname); // drop the one-time code from the address bar
    if (q.get("error")) return setError(q.get("error")!);
    const code = q.get("code");
    if (!code) return;
    setBusy(true);
    api<{ access_token: string }>("/auth/oidc/exchange", { method: "POST", body: { code } })
      .then(async (t) => {
        setToken(t.access_token);
        onLogin(await api<User>("/auth/me"));
        location.hash = "#/";
      })
      .catch((e) => setError(e.message))
      .finally(() => setBusy(false));
  }, [onLogin]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      if (mode === "register") await api("/auth/register", { method: "POST", body: { email, name, password } });
      const t = await api<{ access_token: string }>("/auth/login", { method: "POST", body: { email, password } });
      setToken(t.access_token);
      onLogin(await api<User>("/auth/me"));
    } catch (err) {
      setToken(null);
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="auth-wrap">
      <section className="auth-hero">
        <div className="brand big">
          <span className="logo">
            <BookMarked size={18} />
          </span>
          <span>KB</span>
        </div>
        <h1>Your team's agents, <em>in sync.</em></h1>
        <p className="lead">A knowledge base that your developers and their coding agents write to and search together.</p>
        <ul className="points">
          {POINTS.map(({ icon: Icon, title, text }) => (
            <li key={title}>
              <span className="point-icon">
                <Icon size={16} />
              </span>
              <div>
                <strong>{title}</strong>
                <p>{text}</p>
              </div>
            </li>
          ))}
        </ul>
        <div className="term" aria-hidden="true">
          <div className="term-bar"><i /><i /><i /></div>
          <pre>
            <span className="c">&gt; how did we handle token refresh?</span>{"\n"}
            <span className="m">● kb.search_kb</span> <span className="d">query="token refresh"</span>{"\n"}
            <span className="d">  #14 Auth refactor, Ece · 2d ago</span>{"\n"}
            <span className="d">  #9  Session expiry bug, Kaan · 1w ago</span>{"\n"}
            <span className="g">Ece moved sessions to JWT with refresh rotation…</span>
          </pre>
        </div>
      </section>

      <section className="auth-panel">
        {!cfg ? (
          <p className="muted">Loading…</p>
        ) : (
          <div className="auth-card">
            <h2>{mode === "register" && cfg.password ? "Create your account" : "Welcome back"}</h2>
            <p className="muted">Sign in to your team's knowledge base.</p>
            {cfg.oidc && (
              <a className="btn big sso" href="/auth/oidc/login">
                {cfg.oidc.name === "Google" ? <GoogleMark /> : <KeyRound size={16} />}
                Continue with {cfg.oidc.name}
              </a>
            )}
            {cfg.oidc && cfg.password && <div className="or"><span>or</span></div>}
            {cfg.password && (
              <form onSubmit={submit}>
                <label className="field">
                  <span>Email</span>
                  <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
                </label>
                {mode === "register" && (
                  <label className="field">
                    <span>Name</span>
                    <input className="input" value={name} onChange={(e) => setName(e.target.value)} required />
                  </label>
                )}
                <label className="field">
                  <span>Password</span>
                  <input className="input" type="password" value={password} onChange={(e) => setPassword(e.target.value)} minLength={mode === "register" ? 8 : undefined} required />
                </label>
                <button className="btn primary big" disabled={busy}>{mode === "login" ? "Sign in" : "Create account"}</button>
                <button type="button" className="btn ghost" onClick={() => setMode(mode === "login" ? "register" : "login")}>
                  {mode === "login" ? "Need an account? Register" : "Have an account? Sign in"}
                </button>
              </form>
            )}
            {busy && !cfg.password && <p className="muted">Signing you in…</p>}
            {error && <p className="alert error">{error}</p>}
          </div>
        )}
      </section>
    </div>
  );
}
