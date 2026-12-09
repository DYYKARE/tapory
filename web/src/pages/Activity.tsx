import { useEffect, useState } from "react";
import { Activity as ActivityIcon } from "lucide-react";
import { api, type AuditEvent, type User } from "../api";
import { CATEGORY_LABEL, Timeline, describe, type Category } from "../events";
import { Empty, PageHead, Segmented, Skeleton } from "../ui";

export function ActivityPage({ me }: { me: User }) {
  const [all, setAll] = useState(false);
  const [cat, setCat] = useState<Category | "all">("all");
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    setEvents(null);
    api<AuditEvent[]>(all ? "/audit" : "/audit/me", { params: { limit: 300 } })
      .then((e) => (setEvents(e), setError("")))
      .catch((e) => setError(e.message));
  }, [all]);

  const shown = events?.filter((e) => cat === "all" || describe(e).cat === cat);

  return (
    <>
      <PageHead
        title="Activity"
        sub={all ? "Instance-wide audit log. It records who did what and when, never entry text or search queries." : "Everything done under your account, including by your agents."}
        actions={me.is_admin && (
          <Segmented value={all ? "all" : "me"} onChange={(v) => setAll(v === "all")} options={[{ value: "me", label: "Mine" }, { value: "all", label: "Everyone" }]} />
        )}
      />
      <div className="toolbar">
        <Segmented value={cat} onChange={setCat} options={(Object.keys(CATEGORY_LABEL) as (Category | "all")[]).map((c) => ({ value: c, label: CATEGORY_LABEL[c] }))} />
      </div>
      {error && <p className="alert error">{error}</p>}
      {!shown ? (
        <div className="stack"><Skeleton h={18} w="30%" /><Skeleton h={14} /><Skeleton h={14} w="70%" /></div>
      ) : shown.length === 0 ? (
        <Empty icon={ActivityIcon} title="No activity yet" />
      ) : (
        <div className="panel"><Timeline events={shown} showActor={all} /></div>
      )}
    </>
  );
}
