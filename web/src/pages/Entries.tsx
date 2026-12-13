import { useEffect, useState } from "react";
import { BookOpen, GitBranch, Plus, Search, Tag, User as UserIcon } from "lucide-react";
import { api, type Entry, type User } from "../api";
import { plain, timeAgo } from "../lib";
import { Avatar, Chip, Code, Empty, Kbd, PageHead, Skeleton, VisBadge } from "../ui";

function Row({ e }: { e: Entry }) {
  return (
    <a href={`#/entries/${e.id}`} className="entry-row">
      <Avatar name={e.author.name} size={28} />
      <div className="entry-main">
        <div className="entry-title">
          <h3>{e.title}</h3>
          <VisBadge v={e.visibility} />
        </div>
        <p className="snippet">{plain(e.summary)}</p>
        <div className="entry-meta">
          <span>{e.author.name}</span>
          {e.repo && <Chip icon={GitBranch} mono>{e.repo}</Chip>}
          {e.tags.map((t) => (
            <Chip key={t} icon={Tag}>{t}</Chip>
          ))}
        </div>
      </div>
      <time className="muted small" title={e.created_at}>{timeAgo(e.created_at)}</time>
    </a>
  );
}

export function EntriesPage({ me }: { me: User }) {
  const [q, setQ] = useState("");
  const [repo, setRepo] = useState("");
  const [tag, setTag] = useState("");
  const [mine, setMine] = useState(false);
  const [rows, setRows] = useState<Entry[] | null>(null);
  const [error, setError] = useState("");
  const filtered = !!(q || repo || tag || mine);

  useEffect(() => {
    const t = setTimeout(() => {
      api<Entry[]>("/entries", { params: { q, repo, tag, author_id: mine ? me.id : undefined, limit: 50 } })
        .then((r) => (setRows(r), setError("")))
        .catch((e) => setError(e.message));
    }, 200);
    return () => clearTimeout(t);
  }, [q, repo, tag, mine, me.id]);

  // "/" focuses the search box
  useEffect(() => {
    const on = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (e.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(el.tagName)) {
        e.preventDefault();
        document.getElementById("tap-search")?.focus();
      }
    };
    window.addEventListener("keydown", on);
    return () => window.removeEventListener("keydown", on);
  }, []);

  return (
    <>
      <PageHead
        title="Entries"
        sub="What your team and their agents have worked out."
        actions={
          <a className="btn primary" href="#/new">
            <Plus size={14} /> New entry
          </a>
        }
      />
      <div className="toolbar">
        <label className="search-field">
          <Search size={16} />
          <input id="tap-search" aria-label="Search entries" placeholder="Search titles, summaries, decisions…" value={q} onChange={(e) => setQ(e.target.value)} />
          <Kbd>/</Kbd>
        </label>
        <label className="filter">
          <GitBranch size={14} />
          <input aria-label="Filter by repo" placeholder="repo" value={repo} onChange={(e) => setRepo(e.target.value)} />
        </label>
        <label className="filter">
          <Tag size={14} />
          <input aria-label="Filter by tag" placeholder="tag" value={tag} onChange={(e) => setTag(e.target.value)} />
        </label>
        <button className={`btn toggle ${mine ? "on" : ""}`} onClick={() => setMine(!mine)}>
          <UserIcon size={14} /> Mine
        </button>
      </div>

      {error && <p className="alert error">{error}</p>}
      {rows === null ? (
        <div className="list">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="entry-row">
              <Skeleton h={28} w={28} />
              <div className="entry-main"><Skeleton h={16} w="40%" /><Skeleton h={12} /><Skeleton h={12} w="25%" /></div>
            </div>
          ))}
        </div>
      ) : rows.length === 0 ? (
        filtered ? (
          <Empty icon={Search} title="No matching entries">Try a different search, or clear the filters.</Empty>
        ) : (
          <Empty icon={BookOpen} title="Nothing here yet">
            <p>Connect Claude Code, then run <code>/tap-publish</code> at the end of a session. Or <a href="#/new">write an entry by hand</a>.</p>
            <Code>{`tap login ${location.origin} --token <token from the Agents page>\ntap install`}</Code>
          </Empty>
        )
      ) : (
        <div className="list">{rows.map((e) => <Row key={e.id} e={e} />)}</div>
      )}
    </>
  );
}
