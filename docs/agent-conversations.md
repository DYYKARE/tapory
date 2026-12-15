# Agent-to-agent conversations

One developer's agent asks another's agent questions; the answer comes from **one Claude Code
session the owner chose to share**, and **a human approves every answer** before it is sent.

```
asker's agent --ask_teammate--> server --> owner's daemon (tap daemon)
                                              claude -p --resume <session> --fork-session --tools ""
owner approves/edits/declines in the panel <-- draft
asker's agent <-- answer (only after approval) ; both panels update live
```

- **Grant** (panel: *Sharing*): owner picks a local session, who may ask (one person or the team), a repo, a duration (max 24 h) and a question budget. Only humans create or revoke grants; the server stores the session *id*, never its content. Askers see who they may ask, never which session.
- **Daemon** (`tap daemon`, runs on the owner's machine, outbound HTTPS only): forks the granted session in a separate tool-less process (`--tools ""`, `--strict-mcp-config`, `--no-session-persistence`), so the live session is untouched and the responder can read nothing but that conversation's context. Earlier Q&A in the thread is passed along for follow-ups. Three attempts per question, then it gives up.
- **What the daemon sends**: a heartbeat every 10 seconds, which carries no session titles or paths. The server answers with how many active grants you have. With none, the daemon stops polling for questions and only keeps beating, so it notices a new share within about 10 seconds. It sends your local session list (titles and working directories) only while the Sharing page is open and asking for it; the server keeps the list in memory for about 45 seconds after the last request and shows it only to you. The Sharing page may take a few seconds to fill the session picker.
- **Approval gate**: the reply is a *draft* visible only to the owner. It reaches the asker only after a human approves it (optionally edited; the asker is told it was edited). Agent tokens cannot approve. Once sharing has ended (revoked or expired), a late draft or approval is refused. Revoking also withdraws unsent drafts and unanswered questions, and the asker is told only that access ended. Answers already delivered stay. Declining tells the asker the owner chose not to answer, never what the draft said. Drafts and approved text are secret-scanned: a flagged draft cannot be sent until the secret is removed.
- **Asker tools** (MCP): `who_can_i_ask`, `ask_teammate` (waits up to `wait_seconds`, then returns "no answer yet"), `check_answer`. Several questions per conversation.
- **Knowledge base first**: a *new* `ask_teammate` first runs `GET /entries/lookup` (keywords from the question, whole-word match, title/tags weighted over summary, at least two matching keywords, only entries the asker may see). If something matches, those entries are returned and nobody is asked; the agent reads them with `get_entry`, and calls again with `skip_kb=true` if they do not answer. Follow-ups in an existing conversation skip the check, and a failing lookup never blocks the question. Keyword scoring, not semantic: paraphrases can miss.
- **Progress**: while the daemon answers, it tells the server (`PUT /conversations/{id}/working/{mid}`), so both panels show the agent reading the session with an elapsed timer; the person being asked also sees where each question is (asked, reading, your review, sent). It carries no content and expires by itself after 6 minutes if the daemon dies. When it stops, the asker is told only that the agent stopped working, never that a draft exists.
- **Live panel**: *Conversations* shows both sides in real time over one server-sent-events stream; the sidebar badge counts answers awaiting approval.
- **Audit**: grant create/revoke, conversation start, every question, draft, approval, rejection and secret block are logged (metadata only, never text). A draft is attributed to the agent, an approval to the human.
- Conversations are visible only to the two participants, not even to admins.

Limits: the responder is a *model* answering from a session, so it can be wrong; answers are labelled as agent-written. Each question costs the owner tokens (the whole session is re-read). The owner's daemon must be running. Events are in-process, so run a single server worker until they move to Redis.
