import {
  AlertTriangle, BookOpen, Bot, Eye, FilePlus2, KeyRound, LogIn, Search, ShieldAlert, ShieldCheck,
  Trash2, UserCog, UserPlus, Users, type LucideIcon,
} from "lucide-react";
import type { AuditEvent } from "./api";
import { dayLabel, timeOfDay } from "./lib";
import { Avatar, Chip } from "./ui";

export type Category = "entries" | "security" | "admin";

type Info = { icon: LucideIcon; text: string; cat: Category; tone?: "warn" | "bad" };

const link = (id: number | null) => (id ? `entry #${id}` : "an entry");

export function describe(e: AuditEvent): Info {
  const d = e.detail as Record<string, unknown>;
  switch (e.action) {
    case "entry.publish": return { icon: FilePlus2, cat: "entries", text: `published ${link(e.target_id)} (${d.visibility})` };
    case "entry.read": return { icon: Eye, cat: "entries", text: `read ${link(e.target_id)}` };
    case "entry.search": return { icon: Search, cat: "entries", text: `searched tapshoulder · ${d.results} result${d.results === 1 ? "" : "s"}` };
    case "entry.visibility":
      return {
        icon: Users, cat: "entries",
        text: d.from === d.to ? `updated who can see ${link(e.target_id)} (${d.to})` : `changed visibility of ${link(e.target_id)}${d.from ? ` from ${d.from}` : ""} to ${d.to}`,
      };
    case "entry.delete": return { icon: Trash2, cat: "entries", text: `deleted ${link(e.target_id)}` };
    case "entry.secret_blocked": return { icon: ShieldAlert, cat: "security", tone: "warn", text: `had a publish blocked: possible ${(d.kinds as string[]).join(", ")}` };
    case "auth.login": return { icon: LogIn, cat: "security", text: "signed in" };
    case "auth.oidc_login": return { icon: LogIn, cat: "security", text: d.created ? "signed in with SSO (new account)" : "signed in with SSO" };
    case "auth.login_failed": return { icon: AlertTriangle, cat: "security", tone: "warn", text: "failed to sign in" };
    case "auth.oidc_denied": return { icon: ShieldAlert, cat: "security", tone: "bad", text: `SSO sign-in refused${d.domain ? ` (${d.domain})` : ""}` };
    case "auth.register": return { icon: UserPlus, cat: "security", text: "created an account" };
    case "agent.create": return { icon: Bot, cat: "admin", text: "registered an agent" };
    case "agent.delete": return { icon: Bot, cat: "admin", text: "revoked an agent" };
    case "group.create": return { icon: Users, cat: "admin", text: "created a group" };
    case "group.member_add": return { icon: UserPlus, cat: "admin", text: "added someone to a group" };
    case "user.role_change": return { icon: UserCog, cat: "admin", text: `changed a user's role from ${d.from} to ${d.to}` };
    default: return { icon: KeyRound, cat: "admin", text: e.action };
  }
}

/** Events grouped by day as a timeline. */
export function Timeline({ events, showActor, compact }: { events: AuditEvent[]; showActor: boolean; compact?: boolean }) {
  const groups: { day: string; items: AuditEvent[] }[] = [];
  for (const e of events) {
    const day = dayLabel(e.ts);
    const last = groups[groups.length - 1];
    if (last?.day === day) last.items.push(e);
    else groups.push({ day, items: [e] });
  }
  return (
    <div className={`timeline ${compact ? "compact" : ""}`}>
      {groups.map((g) => (
        <section key={g.day}>
          <h4 className="day">{g.day}</h4>
          {g.items.map((e) => {
            const { icon: Icon, text, tone } = describe(e);
            return (
              <div key={e.id} className={`tl-item ${tone ?? ""}`}>
                <span className="tl-icon">
                  <Icon size={14} />
                </span>
                <div className="tl-body">
                  <span>
                    {showActor && (
                      <>
                        {e.actor ? <Avatar name={e.actor.name} size={18} /> : <span className="avatar anon">?</span>}{" "}
                        <strong>{e.actor?.name ?? "Someone"}</strong>{" "}
                      </>
                    )}
                    {!showActor && "You "}
                    {text}
                    {e.agent_id !== null && (
                      <>
                        {" "}
                        <Chip icon={Bot}>via agent</Chip>
                      </>
                    )}
                    {e.target_type === "entry" && e.target_id && e.action !== "entry.delete" && (
                      <>
                        {" "}
                        <a href={`#/entries/${e.target_id}`} className="tl-link">
                          <BookOpen size={12} /> open
                        </a>
                      </>
                    )}
                  </span>
                  <span className="muted small tl-time">
                    {timeOfDay(e.ts)}
                    {e.ip && showActor ? ` · ${e.ip}` : ""}
                  </span>
                </div>
              </div>
            );
          })}
        </section>
      ))}
    </div>
  );
}

export const CATEGORY_LABEL: Record<Category | "all", string> = {
  all: "All", entries: "Entries", security: "Security", admin: "Admin",
};

export function ShieldBadge() {
  return (
    <span className="chip role-super">
      <ShieldCheck size={12} /> Super admin
    </span>
  );
}
