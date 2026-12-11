import { useEffect, useMemo, useState } from "react";
import { Search } from "lucide-react";
import { api, type Brief, type Group, type Shares, type Visibility } from "./api";
import { Avatar, Segmented, VIS } from "./ui";

export function useDirectory() {
  const [users, setUsers] = useState<Brief[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  useEffect(() => {
    api<Brief[]>("/users").then(setUsers).catch(() => {});
    api<Group[]>("/groups").then(setGroups).catch(() => {});
  }, []);
  return { users, groups };
}

const toggle = (list: number[], id: number) => (list.includes(id) ? list.filter((x) => x !== id) : [...list, id]);

/** Who can see this: segmented control plus, for "shared", a searchable people/group list. */
export function SharingPicker(props: {
  visibility: Visibility;
  shares: Shares;
  onChange: (v: Visibility, s: Shares) => void;
  excludeUserId?: number;
}) {
  const { users, groups } = useDirectory();
  const { visibility, shares, onChange } = props;
  const [q, setQ] = useState("");
  const people = useMemo(
    () => users.filter((u) => u.id !== props.excludeUserId && u.name.toLowerCase().includes(q.toLowerCase())),
    [users, q, props.excludeUserId],
  );
  const grps = useMemo(() => groups.filter((g) => g.name.toLowerCase().includes(q.toLowerCase())), [groups, q]);
  const count = shares.user_ids.length + shares.group_ids.length;

  return (
    <div className="sharing">
      <Segmented
        value={visibility}
        onChange={(v) => onChange(v, shares)}
        options={(Object.keys(VIS) as Visibility[]).map((v) => ({ value: v, label: VIS[v].label, icon: VIS[v].icon }))}
      />
      <p className="muted small">
        {VIS[visibility].help}
        {visibility === "shared" && count > 0 && ` · ${count} selected`}
      </p>
      {visibility === "shared" && (
        <div className="picklist">
          <label className="search-inline">
            <Search size={14} />
            <input aria-label="Find people or groups" placeholder="Find people or groups" value={q} onChange={(e) => setQ(e.target.value)} />
          </label>
          <div className="pick-scroll">
            {grps.map((g) => (
              <label key={`g${g.id}`} className="pick">
                <input type="checkbox" checked={shares.group_ids.includes(g.id)} onChange={() => onChange(visibility, { ...shares, group_ids: toggle(shares.group_ids, g.id) })} />
                <span className="group-dot">#</span>
                <span>{g.name}</span>
                <span className="muted small">group</span>
              </label>
            ))}
            {people.map((u) => (
              <label key={u.id} className="pick">
                <input type="checkbox" checked={shares.user_ids.includes(u.id)} onChange={() => onChange(visibility, { ...shares, user_ids: toggle(shares.user_ids, u.id) })} />
                <Avatar name={u.name} size={20} />
                <span>{u.name}</span>
              </label>
            ))}
            {people.length + grps.length === 0 && <p className="muted small pad">No matches</p>}
          </div>
        </div>
      )}
    </div>
  );
}
