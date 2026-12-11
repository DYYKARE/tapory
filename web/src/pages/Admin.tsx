import { useEffect, useState } from "react";
import { Plus, Shield, ShieldCheck, Users } from "lucide-react";
import { api, type AdminUser, type Brief, type Group, type Role, type User } from "../api";
import { Avatar, Empty, PageHead, Skeleton, useUI } from "../ui";

const ROLE_LABEL: Record<Role, string> = { developer: "Developer", admin: "Admin", super_admin: "Super admin" };

function People({ me }: { me: User }) {
  const { toast } = useUI();
  const [people, setPeople] = useState<AdminUser[] | null>(null);
  const canChange = me.role === "super_admin";
  const reload = () => api<AdminUser[]>("/admin/users").then(setPeople).catch((e) => toast(e.message, "error"));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => void reload(), []);

  async function setRole(u: AdminUser, role: string) {
    try {
      await api(`/admin/users/${u.id}/role`, { method: "PUT", body: { role } });
      toast(`${u.name} is now ${role === "admin" ? "an admin" : "a developer"}`);
      reload();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }

  return (
    <section>
      <h2 className="section-title"><Shield size={16} /> People</h2>
      <p className="muted small">{canChange ? "You can make people admins or developers. Super admins are set in the server configuration." : "Only a super admin can change roles."}</p>
      <div className="panel flush">
        {people === null ? <div className="pad"><Skeleton h={16} /></div> : (
          <table className="table">
            <tbody>
              {people.map((u) => (
                <tr key={u.id}>
                  <td className="who"><Avatar name={u.name} size={28} /><div><strong>{u.name}</strong><span className="muted small">{u.email}</span></div></td>
                  <td className="right">
                    {u.role === "super_admin" ? (
                      <span className="chip role-super"><ShieldCheck size={12} /> {ROLE_LABEL[u.role]}</span>
                    ) : canChange ? (
                      <select className="input sm" aria-label={`Role for ${u.name}`} value={u.role} onChange={(e) => setRole(u, e.target.value)}>
                        <option value="developer">Developer</option>
                        <option value="admin">Admin</option>
                      </select>
                    ) : (
                      <span className={`chip ${u.role === "admin" ? "role-admin" : ""}`}>{ROLE_LABEL[u.role]}</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </section>
  );
}

function GroupCard({ group, users }: { group: Group; users: Brief[] }) {
  const { toast } = useUI();
  const [members, setMembers] = useState<Brief[]>([]);
  const [pick, setPick] = useState("");
  const reload = () => api<Brief[]>(`/groups/${group.id}/members`).then(setMembers).catch((e) => toast(e.message, "error"));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => void reload(), [group.id]);

  async function add() {
    if (!pick) return;
    try {
      await api(`/groups/${group.id}/members/${pick}`, { method: "PUT" });
      setPick("");
      reload();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }

  return (
    <div className="panel">
      <div className="group-head"><span className="group-dot lg">#</span><h3>{group.name}</h3><span className="muted small">{members.length} member{members.length === 1 ? "" : "s"}</span></div>
      <div className="avatars">{members.map((m) => <Avatar key={m.id} name={m.name} size={26} />)}{members.length === 0 && <span className="muted small">No members yet</span>}</div>
      <div className="inline-form">
        <select className="input" aria-label={`Add a member to ${group.name}`} value={pick} onChange={(e) => setPick(e.target.value)}>
          <option value="">Add a member…</option>
          {users.filter((u) => !members.some((m) => m.id === u.id)).map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        <button className="btn" onClick={add} disabled={!pick}>Add</button>
      </div>
    </div>
  );
}

export function AdminPage({ me }: { me: User }) {
  const { toast } = useUI();
  const [groups, setGroups] = useState<Group[]>([]);
  const [users, setUsers] = useState<Brief[]>([]);
  const [name, setName] = useState("");
  const reload = () => api<Group[]>("/groups").then(setGroups);
  useEffect(() => {
    reload();
    api<Brief[]>("/users").then(setUsers);
  }, []);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try {
      await api("/groups", { method: "POST", body: { name } });
      setName("");
      toast("Group created");
      reload();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }

  return (
    <>
      <PageHead title="Admin" sub="People, roles and groups." />
      <div className="stack lg">
        <People me={me} />
        <section>
          <h2 className="section-title"><Users size={16} /> Groups</h2>
          <p className="muted small">Share an entry with “backend” instead of picking people one by one.</p>
          <form className="inline-form" onSubmit={create}>
            <input className="input" aria-label="New group name" placeholder="New group name" value={name} onChange={(e) => setName(e.target.value)} required />
            <button className="btn primary"><Plus size={14} /> Create group</button>
          </form>
          {groups.length === 0 ? <Empty icon={Users} title="No groups yet" /> : <div className="grid2">{groups.map((g) => <GroupCard key={g.id} group={g} users={users} />)}</div>}
        </section>
      </div>
    </>
  );
}
