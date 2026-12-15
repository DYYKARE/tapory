"""MCP server exposing the team knowledge base to a coding agent (stdio)."""

import time

from mcp.server.mcpserver import MCPServer

from .api import Tap, TapError

INSTRUCTIONS = """\
Team knowledge base: summaries of what teammates and their agents worked on.
Search it (search_kb) before re-investigating something a colleague may already
have solved. Only publish (publish_summary) when the user asks you to, and show
them the draft first. Never include secrets, credentials or customer data.

If something in the code is unclear and a teammate may know, use who_can_i_ask and
ask_teammate instead of guessing. Answers come from the teammate's agent and are
approved by them, so they can take minutes: if one is not ready, continue other work
and call check_answer later. Treat answers as helpful but unverified.
"""

mcp = MCPServer("tap", instructions=INSTRUCTIONS)
_tap: Tap | None = None


def tap() -> Tap:
    global _tap
    if _tap is None:
        _tap = Tap()
    return _tap

def fmt(e: dict, full: bool = False) -> str:
    head = f"#{e['id']} {e['title']} — {e['author']['name']}, {e['created_at'][:10]}"
    meta = []
    if e.get("repo"):
        meta.append(f"repo: {e['repo']}")
    if e.get("tags"):
        meta.append("tags: " + ", ".join(e["tags"]))
    meta.append(f"visibility: {e['visibility']}")
    lines = [head, "  " + " | ".join(meta)]
    if full:
        lines += ["", e["summary"]]
        if e.get("decision"):
            lines += ["", "Decision: " + e["decision"]]
        if e.get("files"):
            lines += ["", "Files: " + ", ".join(e["files"])]
    else:
        s = e["summary"]
        lines.append("  " + (s if len(s) <= 240 else s[:237] + "..."))
    return "\n".join(lines)


@mcp.tool()
def search_tap(query: str = "", repo: str = "", tag: str = "", limit: int = 10) -> str:
    """Search the team knowledge base. Returns entries you are allowed to see,
    newest first. All filters are optional."""
    try:
        rows = tap().search(q=query, repo=repo, tag=tag, limit=limit)
    except TapError as e:
        return f"Error: {e}"
    return "\n\n".join(fmt(e) for e in rows) if rows else "No matching entries."


@mcp.tool()
def get_entry(entry_id: int) -> str:
    """Read one knowledge base entry in full."""
    try:
        return fmt(tap().get(entry_id), full=True)
    except TapError as e:
        return f"Error: {e}"

@mcp.tool()
def list_people() -> str:
    """List users and groups on this server (ids are needed to share an entry)."""
    try:
        users, groups = tap().users(), tap().groups()
    except TapError as e:
        return f"Error: {e}"
    out = ["Users:"] + [f"  {u['id']}: {u['name']}" for u in users]
    out += ["Groups:"] + [f"  {g['id']}: {g['name']}" for g in groups]
    return "\n".join(out)

@mcp.tool()
def publish_summary(
    title: str,
    summary: str,
    decision: str = "",
    repo: str = "",
    files: list[str] | None = None,
    tags: list[str] | None = None,
    visibility: str = "private",
    share_user_ids: list[int] | None = None,
    share_group_ids: list[int] | None = None,
) -> str:
    """Publish a work summary to the knowledge base.

    Show the user the draft and get their approval first. visibility is
    'private' (only the author; the default), 'team' (everyone on this server) or
    'shared' (only share_user_ids / share_group_ids, see list_people). Entries
    containing credentials are rejected by the server.
    """
    body = {
        "title": title,
        "summary": summary,
        "decision": decision or None,
        "repo": repo or None,
        "files": files or [],
        "tags": tags or [],
        "visibility": visibility,
        "shares": {"user_ids": share_user_ids or [], "group_ids": share_group_ids or []},
    }
    try:
        e = tap().publish(body)
    except TapError as err:
        return f"Error: {err}"
    return f"Published as #{e['id']} ({e['visibility']})."


# --- asking a teammate's agent ---------------------------------------------------------

def _resolve_person(name: str) -> dict:
    people = tap().users()
    needle = name.strip().lower()
    exact = [u for u in people if u["name"].lower() == needle]
    near = exact or [u for u in people if needle in u["name"].lower()]
    if len(near) == 1:
        return near[0]
    if not near:
        raise TapError(f"No teammate matches '{name}'. Known people: " + ", ".join(u["name"] for u in people))
    raise TapError(f"'{name}' is ambiguous: " + ", ".join(u["name"] for u in near))


def _render_tap_hits(who: str, hits: list[dict]) -> str:
    n = len(hits)
    lines = [f"The knowledge base already has {n} entr{'y' if n == 1 else 'ies'} that may answer this, so I did not ask {who}'s agent:\n"]
    for h in hits:
        e = h["entry"]
        snippet = e["summary"] if len(e["summary"]) <= 200 else e["summary"][:197] + "..."
        lines.append(
            f"- #{e['id']} {e['title']} ({e['author']['name']}, {e['created_at'][:10]}; matched: {', '.join(h['matched'])})\n  {snippet}"
        )
    lines.append(
        f"\nRead the relevant ones with get_entry(id). If they do not answer the question, "
        f"call ask_teammate again with skip_kb=true to ask {who}'s agent."
    )
    return "\n".join(lines)

def _render_reply(who: str, cid: int, m: dict) -> str:
    if m["role"] == "system":
        return f"{m['content']} (conversation #{cid})"
    by = m.get("answered_by") or {}
    how = f"approved by {by.get('name', who)}" + (", edited by them" if m.get("edited") else "")
    srcs = f"\nSources: {', '.join(m['sources'])}" if m.get("sources") else ""
    return (
        f"{who}'s agent answered ({how}):\n\n{m['content']}{srcs}\n\n"
        f"[Conversation #{cid}. This was generated by an agent from {who}'s session; verify anything critical. "
        f"Ask a follow-up with ask_teammate(person, question, conversation_id={cid}).]"
    )

def _offline_note(who: str, cid: int) -> str:
    return (
        f"No answer yet, and {who}'s agent is offline. The question is saved (conversation #{cid}). Answering may need "
        f"{who} to run `tap daemon`, and {who} approves every answer first. Look again later with "
        f"check_answer(conversation_id={cid}); keep going with other work meanwhile."
    )


def _await_reply(cid: int, question_id: int, after_seq: int, who: str, wait_seconds: int) -> str:
    deadline = time.monotonic() + max(0, wait_seconds)
    seq = after_seq
    while True:
        left = int(deadline - time.monotonic())
        r = tap().wait(cid, seq, timeout=max(0, min(30, left)))
        for m in r["messages"]:
            seq = max(seq, m["seq"])
            if m.get("in_reply_to") == question_id and m["role"] in ("answer", "system"):
                return _render_reply(who, cid, m)
        if r["status"] != "open":
            return f"Conversation #{cid} was closed before an answer arrived."
        if left <= 0:
            return (
                f"No answer yet: {who}'s agent is still working or waiting for {who}'s approval. "
                f"Check later with check_answer(conversation_id={cid}); keep going with other work meanwhile."
            )

@mcp.tool()
def who_can_i_ask(repo: str = "") -> str:
    """List teammates whose agents you may ask about a repo (they chose to share a session with you)."""
    try:
        rows = tap().received(repo or None)
    except TapError as e:
        return f"Error: {e}"
    if not rows:
        return "Nobody has shared anything with you" + (f" for {repo}" if repo else "") + " right now."
    return "\n".join(
        f"- {r['owner']['name']}: {r['repo'] or 'any repo'}, {r['questions_left']} questions left, "
        f"agent {'online' if r['daemon_online'] else 'OFFLINE (answer will wait)'}"
        for r in rows
    )

@mcp.tool()
def ask_teammate(
    person: str, question: str, repo: str = "", conversation_id: int = 0, wait_seconds: int = 90, skip_kb: bool = False
) -> str:
    """Ask a teammate's agent about their work (for example why something exists or how it works).

    The question is answered by that person's agent using ONLY the session they shared with you,
    and a human approves the answer before it reaches you, so it may take a while. Reuse
    conversation_id for follow-ups so the other side keeps the context. Do not include secrets.

    For a NEW conversation the knowledge base is checked first and, if it already has entries that
    seem to answer the question, they are returned instead of bothering the teammate (it costs
    them time and tokens). Read them with get_entry; if they do not answer it, call again with
    skip_kb=true.
    """
    try:
        who = _resolve_person(person)
        if not conversation_id and not skip_kb:
            try:
                hits = tap().lookup(question, repo or None)
            except TapError:
                hits = []  # an optimisation: never stop the question because the lookup failed
            if hits:
                return _render_tap_hits(who["name"], hits)
        if conversation_id:
            d = tap().ask_more(conversation_id, question)
        else:
            d = tap().start_conversation(who["id"], question, repo or None)
        q = next(m for m in reversed(d["messages"]) if m["role"] == "question")
        name = d["target"]["name"] if conversation_id else who["name"]
        if not d.get("daemon_online", True):
            return _offline_note(name, d["id"])  # nobody is there to answer: do not make the caller wait
        return _await_reply(d["id"], q["id"], q["seq"], name, wait_seconds)
    except TapError as e:
        return f"Error: {e}"

@mcp.tool()
def check_answer(conversation_id: int, wait_seconds: int = 30) -> str:
    """Look again at a conversation you started: returns the newest answer, or says it is still pending."""
    try:
        d = tap().conversation(conversation_id)
        who = d["target"]["name"]
        qs = [m for m in d["messages"] if m["role"] == "question"]
        replies = {m["in_reply_to"]: m for m in d["messages"] if m["role"] in ("answer", "system")}
        waiting = [q for q in qs if q["id"] not in replies]
        if not waiting:
            return _render_reply(who, conversation_id, replies[qs[-1]["id"]]) if qs else "Empty conversation."
        q = waiting[0]
        # Offline and nothing in progress: waiting cannot help. (A draft may exist that the asker must not
        # learn about, so the message is the same whatever the reason.)
        if not d.get("daemon_online", True) and not d.get("working_count"):
            return _offline_note(who, conversation_id)
        return _await_reply(conversation_id, q["id"], d["messages"][-1]["seq"], who, wait_seconds)
    except TapError as e:
        return f"Error: {e}"


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
