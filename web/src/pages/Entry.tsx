import { useEffect, useState } from "react";
import { ArrowLeft, Calendar, FileText, GitBranch, Lightbulb, Tag, Trash2, User as UserIcon } from "lucide-react";
import { api, type AuditEvent, type Entry, type Shares, type User, type Visibility } from "../api";
import { SharingPicker } from "../components";
import { Timeline } from "../events";
import { fullTime, timeAgo } from "../lib";
import { Avatar, Chip, Empty, Md, Skeleton, VisBadge, useUI } from "../ui";

export function EntryPage({ id, me }: { id: number; me: User }) {
  const { toast, confirm } = useUI();
  const [entry, setEntry] = useState<Entry | null>(null);
  const [error, setError] = useState("");
  const [vis, setVis] = useState<Visibility>("private");
  const [shares, setShares] = useState<Shares>({ user_ids: [], group_ids: [] });
  const [saved, setSaved] = useState<{ vis: Visibility; shares: Shares } | null>(null);
  const [activity, setActivity] = useState<AuditEvent[]>([]);

  useEffect(() => {
    api<Entry>(`/entries/${id}`)
      .then(async (e) => {
        setEntry(e);
        setVis(e.visibility);
        if (e.author.id === me.id) {
          const s = e.visibility === "shared" ? await api<Shares>(`/entries/${id}/shares`) : { user_ids: [], group_ids: [] };
          setShares(s);
          setSaved({ vis: e.visibility, shares: s });
          setActivity(await api<AuditEvent[]>(`/entries/${id}/audit`));
        }
      })
      .catch((e) => setError(e.message));
  }, [id, me.id]);

  if (error)
    return (
      <Empty icon={FileText} title="Entry not found">
        It may not exist, or you may not have access. <a href="#/">Back to all entries</a>
      </Empty>
    );
  if (!entry)
    return (
      <div className="stack">
        <Skeleton h={28} w="50%" /><Skeleton h={14} w="30%" /><Skeleton h={120} />
      </div>
    );

  const mineEntry = entry.author.id === me.id;
  const dirty = !!saved && (vis !== saved.vis || JSON.stringify(shares) !== JSON.stringify(saved.shares));

  async function save() {
    try {
      const e = await api<Entry>(`/entries/${id}/visibility`, { method: "PATCH", body: { visibility: vis, shares } });
      setEntry(e);
      setSaved({ vis, shares });
      setActivity(await api<AuditEvent[]>(`/entries/${id}/audit`));
      toast("Sharing updated");
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }

  async function remove() {
    if (!(await confirm({ title: "Delete this entry?", body: "This permanently removes it for everyone.", confirm: "Delete", danger: true }))) return;
    await api(`/entries/${id}`, { method: "DELETE" });
    toast("Entry deleted");
    location.hash = "#/";
  }

  return (
    <>
      <a href="#/" className="back"><ArrowLeft size={14} /> All entries</a>
      <div className="entry-layout">
        <article>
          <div className="entry-head">
            <h1>{entry.title}</h1>
            <VisBadge v={entry.visibility} />
          </div>
          <div className="byline">
            <Avatar name={entry.author.name} size={22} />
            <strong>{entry.author.name}</strong>
            <span className="muted" title={fullTime(entry.created_at)}>{timeAgo(entry.created_at)}</span>
          </div>
          <Md>{entry.summary}</Md>
          {entry.decision && (
            <aside className="decision">
              <h4><Lightbulb size={14} /> Decision</h4>
              <Md>{entry.decision}</Md>
            </aside>
          )}
          {entry.files.length > 0 && (
            <section className="files">
              <h4><FileText size={14} /> Files touched</h4>
              <div className="chips">
                {entry.files.map((f) => <Chip key={f} mono>{f}</Chip>)}
              </div>
            </section>
          )}
        </article>

        <aside className="side">
          <div className="panel">
            <h4>Details</h4>
            <dl className="meta">
              <dt><UserIcon size={13} /> Author</dt><dd>{entry.author.name}</dd>
              <dt><Calendar size={13} /> Created</dt><dd>{fullTime(entry.created_at)}</dd>
              {entry.repo && (<><dt><GitBranch size={13} /> Repo</dt><dd className="mono">{entry.repo}</dd></>)}
              {entry.tags.length > 0 && (<><dt><Tag size={13} /> Tags</dt><dd className="chips">{entry.tags.map((t) => <Chip key={t}>{t}</Chip>)}</dd></>)}
            </dl>
          </div>

          {mineEntry && (
            <>
              <div className="panel">
                <h4>Who can see this</h4>
                <SharingPicker visibility={vis} shares={shares} excludeUserId={me.id} onChange={(v, s) => (setVis(v), setShares(s))} />
                {dirty && (
                  <div className="save-bar">
                    <button className="btn primary" onClick={save}>Save changes</button>
                    <button className="btn ghost" onClick={() => saved && (setVis(saved.vis), setShares(saved.shares))}>Reset</button>
                  </div>
                )}
              </div>
              <div className="panel">
                <h4>Activity on this entry</h4>
                {activity.length === 0 ? <p className="muted small">Nobody else has opened it yet.</p> : <Timeline events={activity} showActor compact />}
              </div>
              <button className="btn danger" onClick={remove}><Trash2 size={14} /> Delete entry</button>
            </>
          )}
        </aside>
      </div>
    </>
  );
}
