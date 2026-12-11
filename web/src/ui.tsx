import {
  createContext, useCallback, useContext, useEffect, useRef, useState,
  type ReactNode,
} from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy, Globe, Lock, Users, X, type LucideIcon } from "lucide-react";
import type { Visibility } from "./api";
import { copyText, hue, initials } from "./lib";

/* ---------- small pieces ---------- */

export function Avatar({ name, size = 24 }: { name: string; size?: number }) {
  const h = hue(name);
  return (
    <span
      className="avatar"
      title={name}
      style={{
        width: size,
        height: size,
        fontSize: size * 0.4,
        background: `linear-gradient(135deg, hsl(${h} 62% 46%), hsl(${(h + 40) % 360} 62% 36%))`,
      }}
    >
      {initials(name)}
    </span>
  );
}

export const VIS: Record<Visibility, { icon: LucideIcon; label: string; help: string }> = {
  private: { icon: Lock, label: "Private", help: "Only you" },
  team: { icon: Globe, label: "Team", help: "Everyone on this server" },
  shared: { icon: Users, label: "Shared", help: "Only the people and groups you pick" },
};

export function VisBadge({ v }: { v: Visibility }) {
  const { icon: Icon, label } = VIS[v];
  return (
    <span className={`vis ${v}`} title={VIS[v].help}>
      <Icon size={12} /> {label}
    </span>
  );
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="kbd">{children}</kbd>;
}

export function Chip({ children, mono, icon: Icon }: { children: ReactNode; mono?: boolean; icon?: LucideIcon }) {
  return (
    <span className={`chip ${mono ? "mono" : ""}`}>
      {Icon && <Icon size={12} />}
      {children}
    </span>
  );
}

export function Skeleton({ h = 14, w = "100%" }: { h?: number; w?: number | string }) {
  return <span className="skeleton" style={{ height: h, width: w }} />;
}

export function Empty({ icon: Icon, title, children }: { icon: LucideIcon; title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <span className="empty-icon">
        <Icon size={20} />
      </span>
      <h3>{title}</h3>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

export function PageHead({ title, sub, actions }: { title: string; sub?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="page-head">
      <div>
        <h1>{title}</h1>
        {sub && <p className="sub">{sub}</p>}
      </div>
      {actions && <div className="page-actions">{actions}</div>}
    </div>
  );
}

export function Segmented<T extends string>({
  value, options, onChange,
}: {
  value: T;
  options: { value: T; label: string; icon?: LucideIcon }[];
  onChange: (v: T) => void;
}) {
  return (
    <div className="seg" role="tablist">
      {options.map(({ value: v, label, icon: Icon }) => (
        <button key={v} type="button" role="tab" aria-selected={v === value} className={v === value ? "on" : ""} onClick={() => onChange(v)}>
          {Icon && <Icon size={14} />}
          {label}
        </button>
      ))}
    </div>
  );
}

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [done, setDone] = useState(false);
  return (
    <button
      type="button"
      className="btn sm"
      onClick={async () => {
        if (await copyText(text)) {
          setDone(true);
          setTimeout(() => setDone(false), 1500);
        }
      }}
    >
      {done ? <Check size={14} /> : <Copy size={14} />}
      {done ? "Copied" : label}
    </button>
  );
}

/** A shell/code snippet with a copy button. */
export function Code({ children, prompt = true }: { children: string; prompt?: boolean }) {
  return (
    <div className="codeblock">
      <pre>
        {children.split("\n").map((l, i) => (
          <div key={i}>
            {prompt && <span className="prompt">$ </span>}
            {l}
          </div>
        ))}
      </pre>
      <CopyButton text={children} label="" />
    </div>
  );
}

/* ---------- markdown (sanitised: no raw HTML, no remote images) ---------- */

function textOf(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join("");
  if (node && typeof node === "object" && "props" in node) return textOf((node as { props: { children?: ReactNode } }).props.children);
  return "";
}

export function Md({ children }: { children: string }) {
  return (
    <div className="md">
      <Markdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ node: _n, ...p }) => <a {...p} target="_blank" rel="noreferrer noopener" />,
          // Entries are written by agents: never load remote images (tracking / exfiltration).
          img: ({ alt }) => <span className="muted">[image{alt ? `: ${alt}` : ""}]</span>,
          pre: ({ node: _n, children }) => (
            <div className="codeblock md-code">
              <pre>{children}</pre>
              <CopyButton text={textOf(children)} label="" />
            </div>
          ),
        }}
      >
        {children}
      </Markdown>
    </div>
  );
}

/* ---------- modal, confirm, toast ---------- */

export function Modal({ title, onClose, children, wide }: { title: string; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const on = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`modal ${wide ? "wide" : ""}`} role="dialog" aria-modal="true" aria-label={title}>
        <div className="modal-head">
          <h3>{title}</h3>
          <button className="icon-btn" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}

type Toast = { id: number; msg: string; kind: "ok" | "error" };
type ConfirmOpts = { title: string; body?: ReactNode; confirm: string; danger?: boolean };
type Ctx = { toast: (msg: string, kind?: Toast["kind"]) => void; confirm: (o: ConfirmOpts) => Promise<boolean> };
const UICtx = createContext<Ctx>({ toast: () => {}, confirm: async () => false });
export const useUI = () => useContext(UICtx);

export function UIProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<Toast[]>([]);
  const [ask, setAsk] = useState<(ConfirmOpts & { resolve: (v: boolean) => void }) | null>(null);
  const seq = useRef(0);

  const toast = useCallback((msg: string, kind: Toast["kind"] = "ok") => {
    const id = ++seq.current;
    setToasts((t) => [...t, { id, msg, kind }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), kind === "error" ? 6000 : 3000);
  }, []);
  const confirm = useCallback((o: ConfirmOpts) => new Promise<boolean>((resolve) => setAsk({ ...o, resolve })), []);
  const close = (v: boolean) => {
    ask?.resolve(v);
    setAsk(null);
  };

  return (
    <UICtx.Provider value={{ toast, confirm }}>
      {children}
      <div className="toasts" aria-live="polite">
        {toasts.map((t) => (
          <div key={t.id} className={`toast ${t.kind}`}>
            {t.kind === "ok" ? <Check size={14} /> : <X size={14} />}
            {t.msg}
          </div>
        ))}
      </div>
      {ask && (
        <Modal title={ask.title} onClose={() => close(false)}>
          {ask.body && <div className="muted modal-body">{ask.body}</div>}
          <div className="modal-actions">
            <button className="btn" onClick={() => close(false)}>
              Cancel
            </button>
            <button className={`btn ${ask.danger ? "danger-solid" : "primary"}`} autoFocus onClick={() => close(true)}>
              {ask.confirm}
            </button>
          </div>
        </Modal>
      )}
    </UICtx.Provider>
  );
}
