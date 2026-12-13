import { useState } from "react";
import { X } from "lucide-react";
import { api, type Entry, type Shares, type Visibility } from "../api";
import { SharingPicker } from "../components";
import { Md, PageHead, Segmented, useUI } from "../ui";

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

function TagInput({ tags, onChange }: { tags: string[]; onChange: (t: string[]) => void }) {
  const [draft, setDraft] = useState("");
  const add = () => {
    const t = draft.trim().replace(/,$/, "");
    if (t && !tags.includes(t)) onChange([...tags, t]);
    setDraft("");
  };
  return (
    <div className="tag-input">
      {tags.map((t) => (
        <span key={t} className="chip">
          {t}
          <button type="button" aria-label={`Remove ${t}`} onClick={() => onChange(tags.filter((x) => x !== t))}><X size={11} /></button>
        </span>
      ))}
      <input
        aria-label="Add a tag"
        placeholder={tags.length ? "" : "Add a tag and press Enter"}
        value={draft}
        onChange={(e) => (e.target.value.endsWith(",") ? (setDraft(e.target.value), setTimeout(add)) : setDraft(e.target.value))}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.preventDefault(), add());
          if (e.key === "Backspace" && !draft && tags.length) onChange(tags.slice(0, -1));
        }}
        onBlur={add}
      />
    </div>
  );
}

export function NewEntryPage() {
  const { toast } = useUI();
  const [f, setF] = useState({ title: "", summary: "", decision: "", repo: "", files: "" });
  const [tags, setTags] = useState<string[]>([]);
  const [tab, setTab] = useState<"write" | "preview">("write");
  const [vis, setVis] = useState<Visibility>("private");
  const [shares, setShares] = useState<Shares>({ user_ids: [], group_ids: [] });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => setF({ ...f, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setError("");
    setBusy(true);
    try {
      const entry = await api<Entry>("/entries", {
        method: "POST",
        body: { title: f.title, summary: f.summary, decision: f.decision || null, repo: f.repo || null, files: lines(f.files), tags, visibility: vis, shares },
      });
      toast("Entry published");
      location.hash = `#/entries/${entry.id}`;
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHead title="New entry" sub="Write it up by hand. Agents can do this for you with /tap-publish." />
      <form className="entry-layout" onSubmit={submit}>
        <div className="stack">
          <label className="field">
            <span>Title</span>
            <input className="input lg" value={f.title} onChange={set("title")} required maxLength={300} placeholder="What did you work out?" autoFocus />
          </label>
          <div className="field">
            <div className="field-row">
              <span>Summary</span>
              <Segmented value={tab} onChange={setTab} options={[{ value: "write", label: "Write" }, { value: "preview", label: "Preview" }]} />
            </div>
            {tab === "write" ? (
              <textarea className="input" aria-label="Summary" rows={12} value={f.summary} onChange={set("summary")} required placeholder="What was done and why. Markdown is supported." />
            ) : (
              <div className="preview">{f.summary.trim() ? <Md>{f.summary}</Md> : <p className="muted">Nothing to preview yet.</p>}</div>
            )}
          </div>
          <label className="field">
            <span>Decision <em className="muted">optional</em></span>
            <textarea className="input" rows={3} value={f.decision} onChange={set("decision")} placeholder="What was decided, and why" />
          </label>
          {error && <p className="alert error">{error}</p>}
        </div>

        <aside className="side">
          <div className="panel stack">
            <label className="field"><span>Repo</span><input className="input mono" value={f.repo} onChange={set("repo")} placeholder="org/repo" /></label>
            <div className="field"><span>Tags</span><TagInput tags={tags} onChange={setTags} /></div>
            <label className="field"><span>Files <em className="muted">one per line</em></span><textarea className="input mono" rows={3} value={f.files} onChange={set("files")} /></label>
          </div>
          <div className="panel">
            <h4>Who can see this</h4>
            <SharingPicker visibility={vis} shares={shares} onChange={(v, s) => (setVis(v), setShares(s))} />
          </div>
          <p className="muted small">Entries that look like they contain credentials or tokens are rejected.</p>
          <button className="btn primary big" disabled={busy}>Publish</button>
        </aside>
      </form>
    </>
  );
}
