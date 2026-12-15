import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, Check, CircleSlash, Hourglass, Link2, MessagesSquare, Send, ShieldAlert, ShieldCheck, Sparkles, WifiOff, X,
} from "lucide-react";
import { api, type Conv, type ConvDetail, type Msg, type User } from "../api";
import { useLive, useLiveStatus } from "../live";
import { dayLabel, parseTime, timeAgo, timeOfDay } from "../lib";
import { Avatar, Chip, CopyButton, Empty, Md, PageHead, Skeleton, useUI } from "../ui";

/* ───────────────────────── page ───────────────────────── */

export function ConversationsPage({ me, id }: { me: User; id: number | null }) {
  const [list, setList] = useState<Conv[] | null>(null);
  const reload = useCallback(() => api<Conv[]>("/conversations").then(setList).catch(() => {}), []);
  useEffect(() => void reload(), [reload]);
  useLive(reload);

  return (
    <>
      <PageHead
        title="Conversations"
        sub="Your agent and your teammates' agents asking each other questions. An answer about your work is sent only after you approve it."
      />
      <div className={`chat-layout ${id ? "has-open" : ""}`}>
        <div className="chat-list">
          {list === null ? (
            <div className="stack pad">
              <Skeleton h={48} /> <Skeleton h={48} />
            </div>
          ) : list.length === 0 ? (
            <p className="muted pad small">No conversations yet. They appear when an agent asks about a session someone shared.</p>
          ) : (
            list.map((c) => <ConvRow key={c.id} c={c} active={c.id === id} />)
          )}
        </div>
        <div className="chat-pane">
          {id ? (
            <Thread key={id} id={id} me={me} onChanged={reload} />
          ) : (
            <Empty icon={MessagesSquare} title="Pick a conversation">
              Questions to your agent show up here live, with the agent's progress, and answers wait for your approval.
            </Empty>
          )}
        </div>
      </div>
    </>
  );
}

function ConvRow({ c, active }: { c: Conv; active: boolean }) {
  const other = c.my_role === "asker" ? c.target : c.asker;
  return (
    <a href={`#/chats/${c.id}`} className={`chat-row ${active ? "active" : ""} ${c.status === "closed" ? "closed" : ""}`}>
      <Avatar name={other.name} size={34} />
      <div className="chat-row-main">
        <div className="chat-row-top">
          <strong>{c.title}</strong>
          <time className="muted small">{timeAgo(c.updated_at)}</time>
        </div>
        <div className="chat-row-sub">
          <span className="muted small">{c.my_role === "asker" ? `You asked ${other.name}` : `${other.name} asks you`}</span>
          {c.pending_approvals > 0 && <span className="pill amber">{c.pending_approvals} to approve</span>}
          {c.working_count > 0 && c.pending_approvals === 0 && (
            <span className="working-tag"><Sparkles size={11} /> agent working<Dots /></span>
          )}
          {c.status === "closed" && <span className="pill">closed</span>}
        </div>
      </div>
    </a>
  );
}

/* ───────────────────────── pieces ───────────────────────── */

function Dots() {
  return (
    <span className="dots" aria-hidden>
      <i /><i /><i />
    </span>
  );
}

function AgentAvatar({ busy, size = 28 }: { busy?: boolean; size?: number }) {
  return (
    <span className={`agent-av ${busy ? "busy" : ""}`} style={{ width: size, height: size }}>
      <Sparkles size={Math.round(size * 0.5)} />
    </span>
  );
}

function Elapsed({ since }: { since: string }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  const s = Math.max(0, Math.floor((now - parseTime(since).getTime()) / 1000));
  return <span className="elapsed">{Math.floor(s / 60)}:{String(s % 60).padStart(2, "0")}</span>;
}

/** Shown where the answer will appear while the owner's agent is reading the shared session. */
function WorkingCard({ who, mine, since }: { who: string; mine: boolean; since: string }) {
  return (
    <div className="msg right in">
      <div className="bubble working" role="status" aria-live="polite">
        <div className="msg-by">
          <Sparkles size={12} /> {mine ? "Your agent" : `${who}'s agent`} <span className="working-label">is reading the shared session<Dots /></span>
          <Elapsed since={since} />
        </div>
        <div className="shimmer-lines" aria-hidden>
          <span style={{ width: "92%" }} /><span style={{ width: "78%" }} /><span style={{ width: "54%" }} />
        </div>
        {mine && <p className="small muted note">You will review the draft before anything is sent.</p>}
      </div>
      <AgentAvatar busy />
    </div>
  );
}

const STEPS = ["Asked", "Agent reads session", "Your review", "Sent"] as const;

/** For the person being asked: where each question is, which only they can fully know. */
function Pipeline({ stage, declined }: { stage: 0 | 1 | 2 | 3; declined?: boolean }) {
  return (
    <ol className="pipe" aria-label="Progress">
      {STEPS.map((label, i) => {
        const state = i < stage ? "done" : i === stage ? (stage === 3 ? "done" : "now") : "todo";
        return (
          <li key={label} className={state}>
            <span className="pipe-dot">{state === "done" ? <Check size={10} /> : state === "now" ? <i /> : null}</span>
            {i === 3 && declined ? "Declined" : label}
          </li>
        );
      })}
    </ol>
  );
}

function Waiting({ asker, who, online }: { asker: boolean; who: string; online: boolean }) {
  if (!online) {
    return (
      <div className="waiting warn">
        <WifiOff size={14} />
        {asker ? `${who}'s agent is offline. It will pick this up when it's back.` : "Your daemon is offline. Start it with `tap daemon`."}
      </div>
    );
  }
  return (
    <div className="waiting">
      <Hourglass size={14} /> {asker ? `Waiting for ${who}'s answer` : "Queued: your agent will start shortly"}
      <Dots />
    </div>
  );
}

/* ───────────────────────── thread ───────────────────────── */

function Thread({ id, me, onChanged }: { id: number; me: User; onChanged: () => void }) {
  const { toast, confirm } = useUI();
  const live = useLiveStatus();
  const [d, setD] = useState<ConvDetail | null>(null);
  const [missing, setMissing] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  const load = useCallback(
    () =>
      api<ConvDetail>(`/conversations/${id}`)
        .then((x) => (setD(x), setMissing(false)))
        .catch((e) => e.status === 404 && setMissing(true)),
    [id],
  );
  useEffect(() => void load(), [load]);
  useLive((e) => (e === null || e.conversation_id === id) && load());
  // Daemon online/offline changes send no event: poll while the conversation is open. A refetch only
  // replaces `d`; it keeps the thread scroll (the scroll effect watches message counts) and the typed
  // text (each Approval holds its own state and keeps its key, so an edited draft survives).
  const open = d?.status === "open";
  useEffect(() => {
    if (!open) return;
    const t = setInterval(() => void load(), 15000);
    return () => clearInterval(t);
  }, [open, load]);
  useEffect(() => {
    // Block body on purpose: an effect must return a cleanup function or nothing, never a value.
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [d?.messages.length, d?.working.length]);

  const apply = (x: ConvDetail) => (setD(x), onChanged());

  async function close() {
    if (!d || !(await confirm({ title: "Close this conversation?", body: "No more questions can be asked in it. You can still read it.", confirm: "Close" }))) return;
    try {
      apply(await api<ConvDetail>(`/conversations/${id}/close`, { method: "POST" }));
    } catch (e) {
      toast((e as Error).message, "error");
    }
  }

  const view = useMemo(() => {
    if (!d) return null;
    const replies = new Map<number, Msg>();
    for (const m of d.messages) if (m.role !== "question" && m.in_reply_to != null) replies.set(m.in_reply_to, m);
    const working = new Map(d.working.map((w) => [w.message_id, w.since]));
    const stage = new Map<number, { stage: 0 | 1 | 2 | 3; declined: boolean }>();
    for (const m of d.messages) {
      if (m.role !== "question") continue;
      const r = replies.get(m.id);
      if (r?.status === "delivered") stage.set(m.id, { stage: 3, declined: false });
      else if (r?.status === "rejected") stage.set(m.id, { stage: 3, declined: true });
      else if (r?.status === "pending_approval") stage.set(m.id, { stage: 2, declined: false });
      else stage.set(m.id, { stage: working.has(m.id) ? 1 : 0, declined: false });
    }
    const unanswered = d.messages.filter((m) => m.role === "question" && !replies.has(m.id));
    return { working, stage, unanswered };
  }, [d]);

  if (missing) return <Empty icon={CircleSlash} title="Conversation not found">It may belong to someone else.</Empty>;
  if (!d || !view) return <div className="stack pad"><Skeleton h={22} w="50%" /><Skeleton h={70} /><Skeleton h={70} /></div>;

  const asker = d.my_role === "asker";
  const other = asker ? d.target : d.asker;
  let lastDay = "";

  return (
    <div className="thread">
      <div className="thread-head">
        <div className="pair">
          <Avatar name={d.asker.name} size={32} />
          <Avatar name={d.target.name} size={32} />
        </div>
        <div className="grow">
          <h2>{d.title}</h2>
          <div className="thread-meta">
            <span className="muted small">
              {asker ? "Your agent" : `${d.asker.name}'s agent`} <Link2 size={11} className="muted" /> {asker ? `${d.target.name}'s agent` : "you"}
            </span>
            {d.repo && <Chip mono>{d.repo}</Chip>}
            <span className={`dot-status ${d.daemon_online ? "on" : ""}`}>
              {asker ? `${other.name}'s agent ${d.daemon_online ? "online" : "offline"}` : `your daemon ${d.daemon_online ? "online" : "offline"}`}
            </span>
            <span className={`dot-status live ${live ? "on" : ""}`} title={live ? "Updates arrive instantly" : "Reconnecting…"}>
              {live ? "Live" : "Reconnecting"}
            </span>
          </div>
        </div>
        {d.status === "open" ? <button className="btn sm" onClick={close}>Close</button> : <span className="pill">closed</span>}
      </div>

      <div className="thread-body">
        {d.messages.map((m) => {
          const day = dayLabel(m.created_at);
          const divider = day !== lastDay;
          lastDay = day;
          const st = m.role === "question" ? view.stage.get(m.id) : undefined;
          return (
            <div key={m.id} className="turn">
              {divider && <div className="day"><span>{day}</span></div>}
              <Bubble m={m} d={d} me={me} onDone={apply} />
              {!asker && d.status === "open" && st && st.stage < 3 && <Pipeline stage={st.stage} declined={st.declined} />}
            </div>
          );
        })}

        {d.status === "open" &&
          view.unanswered.map((q) =>
            view.working.has(q.id) ? (
              <WorkingCard key={`w${q.id}`} who={d.target.name} mine={!asker} since={view.working.get(q.id)!} />
            ) : (
              <Waiting key={`w${q.id}`} asker={asker} who={d.target.name} online={d.daemon_online} />
            ),
          )}
        <div ref={end} />
      </div>

      <div className="thread-foot">
        {d.status === "closed" ? (
          <><X size={13} /> This conversation is closed.</>
        ) : asker ? (
          <><ShieldCheck size={13} /> Your agent asks; {d.target.name} reviews every answer before you see it.</>
        ) : (
          <><ShieldCheck size={13} /> Your agent drafts from the shared session; nothing is sent until you approve.</>
        )}
      </div>
    </div>
  );
}

/* ───────────────────────── messages ───────────────────────── */

function Bubble({ m, d, me, onDone }: { m: Msg; d: ConvDetail; me: User; onDone: (d: ConvDetail) => void }) {
  const asker = d.my_role === "asker";
  if (m.role === "system") {
    return <div className="sys-note"><CircleSlash size={13} /> {m.content}</div>;
  }
  if (m.role === "question") {
    return (
      <div className="msg left in">
        <Avatar name={d.asker.name} size={28} />
        <div className="bubble">
          <div className="msg-by">
            <Sparkles size={12} /> {asker ? "Your agent" : `${d.asker.name}'s agent`} <span className="tag">asked</span>
            <time>{timeOfDay(m.created_at)}</time>
          </div>
          <p className="plain">{m.content}</p>
        </div>
      </div>
    );
  }
  if (m.status === "pending_approval") return <Approval m={m} d={d} onDone={onDone} />;
  if (m.status === "rejected") {
    return <div className="sys-note"><X size={13} /> You declined the draft. {d.asker.name} was told you chose not to answer.</div>;
  }
  if (m.status === "withdrawn") {
    return <div className="sys-note"><X size={13} /> Sharing ended, so this draft was withdrawn and nothing was sent.</div>;
  }
  const by = m.answered_by;
  return (
    <div className="msg right in">
      <div className="bubble answer">
        <div className="msg-by">
          <Sparkles size={12} /> {asker ? `${d.target.name}'s agent` : "Your agent"}
          <span className="approved" title="A human reviewed this before it was sent">
            <ShieldCheck size={12} /> {by ? `Approved by ${by.id === me.id ? "you" : by.name}` : "Approved"}
          </span>
          {m.edited && <span className="tag">edited</span>}
          <time>{timeOfDay(m.created_at)}</time>
        </div>
        <Md>{m.content}</Md>
        {m.sources.length > 0 && <div className="chips src">{m.sources.map((s) => <Chip key={s}>{s}</Chip>)}</div>}
        <div className="bubble-foot">
          {asker && <span className="small muted">Written by an agent from a shared session. Check anything critical.</span>}
          <CopyButton text={m.content} label="Copy" />
        </div>
      </div>
      <Avatar name={d.target.name} size={28} />
    </div>
  );
}

function Approval({ m, d, onDone }: { m: Msg; d: ConvDetail; onDone: (d: ConvDetail) => void }) {
  const { toast } = useUI();
  const [text, setText] = useState(m.content);
  const [declining, setDeclining] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const changed = text !== m.content;
  const blocked = m.warnings.length > 0 && !changed;
  const question = useMemo(() => d.messages.find((q) => q.id === m.in_reply_to)?.content, [d, m]);

  async function send(path: string, body: unknown, ok: string) {
    setBusy(true);
    try {
      onDone(await api<ConvDetail>(`/conversations/${d.id}/messages/${m.id}/${path}`, { method: "POST", body }));
      toast(ok);
    } catch (e) {
      toast((e as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="approval in">
      <div className="approval-head">
        <ShieldAlert size={15} />
        <strong>Your agent drafted this answer</strong>
        <span className="muted small">Nothing has been sent to {d.asker.name}.</span>
      </div>
      {question && <p className="approval-q muted small">In reply to: “{question.length > 160 ? question.slice(0, 160) + "…" : question}”</p>}
      {m.warnings.length > 0 && (
        <div className="alert error warn-secret">
          <AlertTriangle size={14} /> Possible secrets in this draft ({m.warnings.join(", ")}). Remove them before it can be sent.
        </div>
      )}
      <textarea className="input approval-text" value={text} onChange={(e) => setText(e.target.value)} rows={Math.min(14, Math.max(4, text.split("\n").length + 1))} aria-label="Draft answer" />
      {m.sources.length > 0 && <div className="chips src">{m.sources.map((s) => <Chip key={s}>{s}</Chip>)}</div>}
      {declining ? (
        <div className="approval-actions">
          <input className="input" aria-label="Reason for declining, shown to them (optional)" placeholder="Reason shown to them (optional)" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} autoFocus />
          <button className="btn danger" disabled={busy} onClick={() => send("reject", { reason: reason || null }, "Declined")}>Decline</button>
          <button className="btn ghost" onClick={() => setDeclining(false)}>Back</button>
        </div>
      ) : (
        <div className="approval-actions">
          <button className="btn primary" disabled={busy || !text.trim() || blocked} title={blocked ? "Remove the flagged secrets first" : undefined} onClick={() => send("approve", changed ? { content: text } : {}, "Answer sent")}>
            {changed ? <Send size={14} /> : <Check size={14} />} {changed ? "Send edited answer" : "Approve & send"}
          </button>
          <button className="btn ghost" disabled={busy} onClick={() => setDeclining(true)}>Decline…</button>
        </div>
      )}
    </div>
  );
}
