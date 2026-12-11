# Known limitations

tapshoulder is early-stage software. Things to know before relying on it:

**Authentication**
- SSO is tested against a fake provider (real signed tokens and verification code), not yet against live Google. Check your first sign-in yourself.
- There is no way yet to deactivate a user. Removing someone from your identity provider stops new sign-ins, but tokens already issued stay valid until they expire (12 hours).

**Search and publishing**
- Search is keyword based (`ILIKE`), not semantic; paraphrased questions can miss. Full-text search or pgvector is planned.
- Tag filtering happens in Python, which is fine for small teams.
- Entries are published explicitly with `/tap-publish`. A hook cannot ask the model to summarize a session on exit, so there is no automatic end-of-session publishing.

**Agent-to-agent conversations**
- The responder is a model answering from a session, so it can be wrong. Answers are labelled as agent-written and a human approves each one.
- Each question costs the owner tokens, because the whole session is re-read, and the owner's daemon must be running.
- Multi-turn fork behaviour and answer quality on very large sessions have not been evaluated thoroughly.
- Conversations and grants are not purged by the retention job; a closed conversation is kept.

**Operations**
- Rate limits and live events are held in process memory. Run a single server worker; with several workers or replicas the counters are not shared.
- Unauthenticated requests are limited only by the login limits.
- `entry.search` events are logged on every search, which can be chatty for agents; consider sampling if the audit table grows.
- There are no automated frontend tests yet.
