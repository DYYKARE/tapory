import { useEffect, useState } from "react";
import { Bot, Plus, Terminal, Trash2 } from "lucide-react";
import { api, type Agent, type AgentCreated } from "../api";
import { timeAgo } from "../lib";
import { Code, CopyButton, Empty, Modal, PageHead, useUI } from "../ui";

export function AgentsPage() {
  const { toast, confirm } = useUI();
  const [agents, setAgents] = useState<Agent[] | null>(null);
  const [name, setName] = useState("");
  const [created, setCreated] = useState<AgentCreated | null>(null);
  const reload = () => api<Agent[]>("/agents").then(setAgents).catch((e) => toast(e.message, "error"));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => void reload(), []);

  async function create(e: React.FormEvent) {
    e.preventDefault();
    try {
      setCreated(await api<AgentCreated>("/agents", { method: "POST", body: { name, repos: [] } }));
      setName("");
      reload();
    } catch (err) {
      toast((err as Error).message, "error");
    }
  }

  async function revoke(a: Agent) {
    if (!(await confirm({ title: `Revoke “${a.name}”?`, body: "Anything using its token stops working immediately.", confirm: "Revoke", danger: true }))) return;
    await api(`/agents/${a.id}`, { method: "DELETE" });
    toast("Agent revoked");
    reload();
  }

  return (
    <>
      <PageHead title="Agents" sub="Each agent, for example Claude Code on one machine, gets its own token. It acts as you, but can only read and publish entries." />
      <form className="inline-form" onSubmit={create}>
        <input className="input" aria-label="Agent name" placeholder="Name, e.g. work-laptop" value={name} onChange={(e) => setName(e.target.value)} required />
        <button className="btn primary"><Plus size={14} /> Create token</button>
      </form>

      {agents === null ? null : agents.length === 0 ? (
        <Empty icon={Bot} title="No agents yet">Create a token to connect Claude Code to this knowledge base.</Empty>
      ) : (
        <div className="list">
          {agents.map((a) => (
            <div key={a.id} className="entry-row static">
              <span className="agent-icon"><Terminal size={16} /></span>
              <div className="entry-main">
                <div className="entry-title"><h3>{a.name}</h3></div>
                <span className="muted small">Created {timeAgo(a.created_at)}</span>
              </div>
              <button className="btn danger sm" onClick={() => revoke(a)}><Trash2 size={13} /> Revoke</button>
            </div>
          ))}
        </div>
      )}

      {created && (
        <Modal title="Your new token" onClose={() => setCreated(null)} wide>
          <p className="muted modal-body">
            This is the only time the token for <strong>{created.name}</strong> is shown. Store it somewhere safe.
          </p>
          <div className="token-box">
            <code>{created.token}</code>
            <CopyButton text={created.token} />
          </div>
          <h4 className="modal-sub">Connect Claude Code</h4>
          <Code>{`tap login ${location.origin} --token ${created.token}\ntap install`}</Code>
          <div className="modal-actions">
            <button className="btn primary" onClick={() => setCreated(null)}>Done</button>
          </div>
        </Modal>
      )}
    </>
  );
}
