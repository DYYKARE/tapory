import { useCallback, useEffect, useMemo, useState } from "react";
import { Check, Cpu, Radio, Share2, Trash2, Users } from "lucide-react";
import { api, type Brief, type DaemonStatus, type Grant, type ReceivedGrant } from "../api";
import { useLive } from "../live";
import { timeAgo, timeLeft } from "../lib";
import { Avatar, Chip, Code, Empty, PageHead, useUI } from "../ui";

function state(g: Grant): { label: string; on: boolean } {
  if (g.revoked_at) return { label: "revoked", on: false };
  if (new Date(g.expires_at.endsWith("Z") || /[+-]\d\d:\d\d$/.test(g.expires_at) ? g.expires_at : g.expires_at + "Z") <= new Date()) return { label: "expired", on: false };
  if (g.used_questions >= g.max_questions) return { label: "used up", on: false };
  return { label: timeLeft(g.expires_at), on: true };
}

export function SharingPage({ me }: { me: Brief }) {
  const { toast, confirm } = useUI();
  const [daemon, setDaemon] = useState<DaemonStatus | null>(null);
  const [grants, setGrants] = useState<Grant[] | null>(null);
  const [people, setPeople] = useState<Brief[]>([]);
  const [received, setReceived] = useState<ReceivedGrant[]>([]);

  const reload = useCallback(() => {
    api<DaemonStatus>("/daemon/status").then(setDaemon).catch(() => {});
    api<Grant[]>("/grants").then(setGrants).catch(() => {});
    api<ReceivedGrant[]>("/grants/received").then(setReceived).catch(() => {});
  }, []);
  useEffect(() => {
    reload();
    api<Brief[]>("/users").then((u) => setPeople(u.filter((x) => x.id !== me.id))).catch(() => {});
    const t = setInterval(() => {
      api<DaemonStatus>("/daemon/status").then(setDaemon).catch(() => {});
      api<ReceivedGrant[]>("/grants/received").then(setReceived).catch(() => {}); // teammates' agents may have gone offline
    }, 15000);
    return () => clearInterval(t);
  }, [reload, me.id]);
  // The daemon only uploads its session list once the panel asks (the status call), so the first
  // answer is often "online, no sessions yet": look again every 3 s for up to ~30 s.
  const waiting = !!daemon?.online && daemon.sessions.length === 0;
  const [gaveUp, setGaveUp] = useState(false);
  useEffect(() => {
    if (!waiting) { setGaveUp(false); return; }
    const t = setInterval(() => api<DaemonStatus>("/daemon/status").then(setDaemon).catch(() => {}), 3000);
    const stop = setTimeout(() => setGaveUp(true), 30000);
    return () => { clearInterval(t); clearTimeout(stop); };
  }, [waiting]);
  const fetching = waiting && !gaveUp;
  useLive((e) => e === null && reload());

  const [session, setSession] = useState("");
  const [grantee, setGrantee] = useState("");
  const [repo, setRepo] = useState("");
  const [hours, setHours] = useState(2);
  const [max, setMax] = useState(20);
  const [busy, setBusy] = useState(false);
  const name = useMemo(() => new Map(people.map((p) => [p.id, p.name])), [people]);
  const picked = daemon?.sessions.find((s) => s.id === session);

  async function share(e: React.FormEvent) {
    e.preventDefault();
    if (!picked) return;
    setBusy(true);
    try {
      await api("/grants", {
        method: "POST",
        body: { session_id: picked.id, session_title: picked.title, grantee_id: grantee ? Number(grantee) : null, repo: repo.trim() || null, hours, max_questions: max },
      });
      toast("Session shared");
      reload();
    } catch (err) {
      toast((err as Error).message, "error");
    } finally {
      setBusy(false);
    }
  }

  async function revoke(g: Grant) {
    if (!(await confirm({ title: "Stop sharing this session?", body: "Open questions are withdrawn from your daemon. Answers already sent stay in their conversations.", confirm: "Stop sharing", danger: true }))) return;
    await api(`/grants/${g.id}`, { method: "DELETE" });
    toast("Sharing stopped");
    reload();
  }

  return (
    <>
      <PageHead
        title="Sharing"
        sub="Let teammates' agents ask questions that your agent answers using one Claude Code session of yours. You approve every answer before it is sent."
      />

      <section className="panel">
        <div className="section-title"><Cpu size={16} /> Your daemon</div>
        <p className="small"><span className={`dot-status ${daemon?.online ? "on" : ""}`}>{daemon?.online ? "Online" : "Offline"}</span></p>
        <p className="small muted">The daemon runs on your machine, answers from the session you share, and never lets anyone see the session itself.</p>
        {daemon && !daemon.online && <Code>{"tap daemon"}</Code>}
      </section>

      <section className="panel">
        <div className="section-title"><Share2 size={16} /> Share a session</div>
        {fetching ? (
          <p className="small muted">Getting your sessions from the daemon…</p>
        ) : !daemon?.online || daemon.sessions.length === 0 ? (
          <p className="small muted">Start the daemon above first. It reports which Claude Code sessions exist on your machine (their titles stay visible only to you).</p>
        ) : (
          <form className="stack" onSubmit={share}>
            <label className="field">
              <span>Session</span>
              <select className="input" value={session} onChange={(e) => setSession(e.target.value)} required>
                <option value="">Choose a session…</option>
                {daemon.sessions.map((s) => (
                  <option key={s.id} value={s.id}>
                    {(s.title || s.id.slice(0, 8)) + (s.cwd ? `  ·  ${s.cwd.split("/").slice(-2).join("/")}` : "") + (s.updated_at ? `  ·  ${timeAgo(s.updated_at)}` : "")}
                  </option>
                ))}
              </select>
            </label>
            <div className="grid2">
              <label className="field">
                <span>Who can ask</span>
                <select className="input" value={grantee} onChange={(e) => setGrantee(e.target.value)}>
                  <option value="">Anyone on the team</option>
                  {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </label>
              <label className="field">
                <span>Repo <em>(optional, blank = any)</em></span>
                <input className="input" value={repo} onChange={(e) => setRepo(e.target.value)} placeholder="e.g. api" />
              </label>
              <label className="field">
                <span>For how long</span>
                <select className="input" value={hours} onChange={(e) => setHours(Number(e.target.value))}>
                  {[1, 2, 4, 8, 24].map((h) => <option key={h} value={h}>{h} hour{h > 1 ? "s" : ""}</option>)}
                </select>
              </label>
              <label className="field">
                <span>At most this many questions</span>
                <input className="input" type="number" min={1} max={200} value={max} onChange={(e) => setMax(Math.max(1, Math.min(200, Number(e.target.value) || 1)))} />
              </label>
            </div>
            <p className="small muted">
              Their questions are answered from this one session only, with no tools. The session is read on your machine; the server only stores its id.
            </p>
            <div><button className="btn primary" disabled={!picked || busy}><Check size={14} /> Share</button></div>
          </form>
        )}
      </section>

      <h3 className="section-title sp"><Radio size={16} /> What you are sharing</h3>
      {grants === null ? null : grants.length === 0 ? (
        <Empty icon={Share2} title="Nothing shared">Nobody can ask your agent anything right now.</Empty>
      ) : (
        <div className="list">
          {grants.map((g) => {
            const s = state(g);
            return (
              <div key={g.id} className={`entry-row static ${s.on ? "" : "dim"}`}>
                <span className="agent-icon"><Share2 size={16} /></span>
                <div className="entry-main">
                  <div className="entry-title"><h3>{g.session_title || `Session ${g.session_id.slice(0, 8)}`}</h3></div>
                  <div className="entry-meta">
                    <span className="small muted">{g.grantee_id ? `For ${name.get(g.grantee_id) ?? "one person"}` : "For anyone on the team"}</span>
                    {g.repo ? <Chip mono>{g.repo}</Chip> : <span className="small muted">any repo</span>}
                    <span className="small muted">{g.used_questions}/{g.max_questions} questions</span>
                  </div>
                </div>
                <span className={`pill ${s.on ? "green" : ""}`}>{s.label}</span>
                {s.on && <button className="btn danger sm" onClick={() => revoke(g)}><Trash2 size={13} /> Stop</button>}
              </div>
            );
          })}
        </div>
      )}

      <h3 className="section-title sp"><Users size={16} /> Shared with you</h3>
      {received.length === 0 ? (
        <p className="small muted">Nobody has shared a session with you right now. Your agent finds these with <code>who_can_i_ask</code>.</p>
      ) : (
        <div className="list">
          {received.map((r) => (
            <div key={r.owner.id} className="entry-row static">
              <Avatar name={r.owner.name} size={32} />
              <div className="entry-main">
                <div className="entry-title"><h3>{r.owner.name}</h3></div>
                <div className="entry-meta">
                  {r.repo ? <Chip mono>{r.repo}</Chip> : <span className="small muted">any repo</span>}
                  <span className="small muted">{r.questions_left} questions left · {timeLeft(r.expires_at)}</span>
                </div>
              </div>
              <span className={`dot-status ${r.daemon_online ? "on" : ""}`}>{r.daemon_online ? "agent online" : "agent offline"}</span>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
