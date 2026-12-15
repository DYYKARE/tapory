const TOKEN_KEY = "tap_token";

export const getToken = () => localStorage.getItem(TOKEN_KEY);
export const setToken = (t: string | null) =>
  t ? localStorage.setItem(TOKEN_KEY, t) : localStorage.removeItem(TOKEN_KEY);

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export type Visibility = "private" | "team" | "shared";
export type Brief = { id: number; name: string };
export type Role = "developer" | "admin" | "super_admin";
export type User = Brief & { email: string; is_admin: boolean; role: Role };
export type AdminUser = Brief & { email: string; role: Role; created_at: string };
export type AuthConfig = { password: boolean; oidc: { name: string } | null };
export type Group = Brief;
export type Shares = { user_ids: number[]; group_ids: number[] };
export type Entry = {
  id: number;
  title: string;
  summary: string;
  decision: string | null;
  repo: string | null;
  files: string[];
  tags: string[];
  visibility: Visibility;
  author: Brief;
  created_at: string;
};
export type Agent = { id: number; name: string; repos: string[]; created_at: string };
export type AgentCreated = Agent & { token: string };

export async function api<T>(
  path: string,
  opts: { method?: string; body?: unknown; params?: Record<string, string | number | undefined> } = {},
): Promise<T> {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(opts.params ?? {})) if (v !== undefined && v !== "") qs.set(k, String(v));
  const url = qs.size ? `${path}?${qs}` : path;
  const token = getToken();
  const res = await fetch(url, {
    method: opts.method ?? "GET",
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(opts.body !== undefined ? { "Content-Type": "application/json" } : {}),
    },
    body: opts.body !== undefined ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401 && token) {
    setToken(null);
    window.dispatchEvent(new Event("tap-logout"));
  }
  if (!res.ok) {
    const data = await res.json().catch(() => ({}));
    const d = data.detail;
    const msg = Array.isArray(d) ? d.map((e) => e.msg).join("; ") : (d ?? res.statusText);
    throw new ApiError(res.status, String(msg));
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

export type AuditEvent = {
  id: number;
  ts: string;
  actor: Brief | null;
  agent_id: number | null;
  action: string;
  target_type: string | null;
  target_id: number | null;
  ip: string | null;
  detail: Record<string, unknown>;
};

// ---- agent-to-agent conversations ------------------------------------------------

export type Msg = {
  id: number;
  seq: number;
  role: "question" | "answer" | "system";
  content: string;
  status: "delivered" | "pending_approval" | "rejected" | "withdrawn";
  in_reply_to: number | null;
  edited: boolean;
  warnings: string[];
  sources: string[];
  note: string | null;
  answered_by: Brief | null;
  created_at: string;
};
export type Conv = {
  id: number;
  title: string;
  repo: string | null;
  status: "open" | "closed";
  asker: Brief;
  target: Brief;
  my_role: "asker" | "target";
  pending_approvals: number;
  working_count: number;
  last_message: string | null;
  daemon_online: boolean;
  created_at: string;
  updated_at: string;
};
export type Working = { message_id: number; since: string };
export type ConvDetail = Conv & { messages: Msg[]; working: Working[] };
export type Grant = {
  id: number;
  grantee_id: number | null;
  repo: string | null;
  session_id: string;
  session_title: string | null;
  expires_at: string;
  max_questions: number;
  used_questions: number;
  revoked_at: string | null;
  created_at: string;
};
export type ReceivedGrant = { owner: Brief; repo: string | null; expires_at: string; questions_left: number; daemon_online: boolean };
export type LocalSession = { id: string; title: string | null; cwd: string | null; updated_at: string | null };
export type DaemonStatus = { online: boolean; sessions: LocalSession[] };
export type LiveEvent = { type: "conversation" | "message" | "draft" | "working"; conversation_id: number; message_id?: number };
