import { Logo } from "./Logo";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  Activity as ActivityIcon, Bot, CornerDownLeft, FileText, Library, LogOut, Moon, Plus,
  MessagesSquare, Search, Share2, Shield, Sun, type LucideIcon,
} from "lucide-react";
import { api, type Conv, type Entry, type User } from "./api";
import { useLive } from "./live";
import { applyTheme, currentTheme, timeAgo, type Theme } from "./lib";
import { Avatar, Kbd, useUI } from "./ui";

type Nav = { href: string; label: string; icon: LucideIcon; admin?: boolean };
const NAV: Nav[] = [
  { href: "/", label: "Entries", icon: Library },
  { href: "/new", label: "New entry", icon: Plus },
  { href: "/chats", label: "Conversations", icon: MessagesSquare },
  { href: "/sharing", label: "Sharing", icon: Share2 },
  { href: "/activity", label: "Activity", icon: ActivityIcon },
  { href: "/agents", label: "Agents", icon: Bot },
  { href: "/admin", label: "Admin", icon: Shield, admin: true },
];

const ROLE: Record<User["role"], string> = { developer: "Developer", admin: "Admin", super_admin: "Super admin" };

export function Layout({ me, route, onLogout, children }: { me: User; route: string; onLogout: () => void; children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(currentTheme());
  const [palette, setPalette] = useState(false);
  const nav = NAV.filter((n) => !n.admin || me.is_admin);
  const { toast } = useUI();
  const [pending, setPending] = useState(0);
  const refreshPending = () =>
    api<Conv[]>("/conversations").then((l) => setPending(l.reduce((n, c) => n + c.pending_approvals, 0))).catch(() => {});
  useLive((e) => {
    refreshPending();
    if (e?.type === "draft") toast("Your agent drafted an answer that needs your approval");
  });
  const toggleTheme = () => {
    const t: Theme = theme === "dark" ? "light" : "dark";
    applyTheme(t);
    setTheme(t);
  };

  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPalette((p) => !p);
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  return (
    <div className="app">
      <aside className="sidebar">
        <a href="#/" className="brand">
          <Logo size={26} />
          <span>Tapory</span>
        </a>
        <button className="search-trigger" onClick={() => setPalette(true)}>
          <Search size={14} />
          <span>Search or jump to…</span>
          <Kbd>⌘K</Kbd>
        </button>
        <nav>
          {nav.map(({ href, label, icon: Icon }) => (
            <a key={href} href={`#${href}`} className={route === href || (href === "/" && route.startsWith("/entries")) || (href === "/chats" && route.startsWith("/chats/")) ? "active" : ""}>
              <Icon size={16} />
              {label}
              {href === "/chats" && pending > 0 && <span className="nav-badge" title="Answers waiting for your approval">{pending}</span>}
            </a>
          ))}
        </nav>
        <div className="sidebar-foot">
          <div className="me">
            <Avatar name={me.name} size={30} />
            <div className="me-text">
              <strong>{me.name}</strong>
              <span className="muted small">{ROLE[me.role]}</span>
            </div>
          </div>
          <div className="foot-actions">
            <button className="icon-btn" onClick={toggleTheme} aria-label="Toggle theme" title="Toggle theme">
              {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
            </button>
            <button className="icon-btn" onClick={onLogout} aria-label="Sign out" title="Sign out">
              <LogOut size={16} />
            </button>
          </div>
        </div>
      </aside>
      <main className="main">
        <div className="page">{children}</div>
      </main>
      {palette && <Palette me={me} nav={nav} onClose={() => setPalette(false)} onTheme={toggleTheme} onLogout={onLogout} />}
    </div>
  );
}

type Item = { key: string; icon: LucideIcon; label: string; hint?: ReactNode; run: () => void };

function Palette({ nav, onClose, onTheme, onLogout }: { me: User; nav: Nav[]; onClose: () => void; onTheme: () => void; onLogout: () => void }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<Entry[]>([]);
  const [sel, setSel] = useState(0);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);

  useEffect(() => {
    if (!q.trim()) return setResults([]);
    const t = setTimeout(() => api<Entry[]>("/entries", { params: { q, limit: 6 } }).then(setResults).catch(() => {}), 150);
    return () => clearTimeout(t);
  }, [q]);

  const go = (href: string) => () => {
    location.hash = `#${href}`;
    onClose();
  };
  const items: Item[] = useMemo(() => {
    const needle = q.trim().toLowerCase();
    const actions: Item[] = [
      ...nav.map((n) => ({ key: n.href, icon: n.icon, label: n.label, hint: "Go to", run: go(n.href) })),
      { key: "theme", icon: Sun, label: "Toggle theme", run: () => (onTheme(), onClose()) },
      { key: "out", icon: LogOut, label: "Sign out", run: () => (onClose(), onLogout()) },
    ].filter((a) => !needle || a.label.toLowerCase().includes(needle));
    const found: Item[] = results.map((e) => ({
      key: `e${e.id}`, icon: FileText, label: e.title,
      hint: <span className="muted small">{e.author.name} · {timeAgo(e.created_at)}</span>, run: go(`/entries/${e.id}`),
    }));
    return [...found, ...actions];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, results, nav]);

  useEffect(() => setSel(0), [q, results]);

  function onKey(e: React.KeyboardEvent) {
    if (e.key === "Escape") onClose();
    else if (e.key === "ArrowDown") (e.preventDefault(), setSel((s) => Math.min(s + 1, items.length - 1)));
    else if (e.key === "ArrowUp") (e.preventDefault(), setSel((s) => Math.max(s - 1, 0)));
    else if (e.key === "Enter") items[sel]?.run();
  }

  return (
    <div className="overlay top" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="palette" role="dialog" aria-label="Command palette" onKeyDown={onKey}>
        <div className="palette-input">
          <Search size={16} />
          <input ref={input} aria-label="Search entries, or type a command" placeholder="Search entries, or type a command…" value={q} onChange={(e) => setQ(e.target.value)} />
          <Kbd>esc</Kbd>
        </div>
        <div className="palette-list">
          {items.length === 0 && <p className="muted pad">Nothing found.</p>}
          {items.map((it, i) => (
            <button key={it.key} className={`palette-item ${i === sel ? "sel" : ""}`} onMouseMove={() => setSel(i)} onClick={it.run}>
              <it.icon size={16} />
              <span className="grow">{it.label}</span>
              {it.hint && <span className="muted small">{it.hint}</span>}
              {i === sel && <CornerDownLeft size={14} className="muted" />}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
