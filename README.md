# tapshoulder

tapshoulder: a shared knowledge base for teams working with coding agents. Developers publish
session summaries; teammates (and their agents) search them. Phase 2 adds live
agent-to-agent conversations, governed by the same permission model.

## Layout

```
client/tap_mcp/      MCP server, `tap` CLI, daemon, /tap-publish command
server/main.py       FastAPI app
server/api/          routers + dependencies
server/auth/         OIDC and roles
server/core/         config, db, migrations, rate limiting, security
server/migrations/   Alembic environment and versions
server/services/     audit, broker, chat, lookup, secret scan
web/                 React panel
```

## Status

| Phase | Scope | State |
|---|---|---|
| 1a | Server: accounts, knowledge-base entries, visibility/sharing, secret scan, agent registry | done |
| 1b | MCP server (`search_tap`, `get_entry`, `list_people`, `publish_summary`), `tap` CLI, `/tap-publish` command | done |
| 1c | Web panel (browse/search, publish, sharing picker, agent tokens, groups) | done |
| 1e | Audit log + rate limiting (prerequisite for phase 2) | done |
| 1d | OIDC sign-in (Google / any OIDC provider) + roles (developer, admin, super_admin) | done, tested against a fake provider only |
| 2a | Agent-to-agent conversations: grants, daemon, approval gate, MCP tools, live panel | done, see below |
| 2b | Smarter routing (knowledge-base-first lookup, who-knows-what), promoting approved answers into repo knowledge | todo |

## Run

```bash
# dev (run from server/; modules are top-level: main, core, services, api, auth)
cd server && python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/uvicorn main:app --reload      # sqlite, http://localhost:8000/docs
.venv/bin/python -m pytest

# docker (Postgres)
TAP_JWT_SECRET=$(openssl rand -hex 32) docker compose up --build
```

Nobody is promoted automatically: set `TAP_SUPER_ADMIN_EMAILS` to make yourself a super admin. Copy
`.env.example` to `.env` for all settings.

## Database migrations

The schema is managed by Alembic (`server/migrations/`). The server applies pending
migrations at startup (`core/migrations.py`); a database created before Alembic is stamped
as the baseline instead of being recreated. After changing `server/models.py`:

```bash
cd server
.venv/bin/alembic revision --autogenerate -m "describe the change"   # review the generated file
.venv/bin/alembic upgrade head                                       # or just start the server
```

`tests/test_migrations.py` fails if the models and the migrations drift apart. SQLite
migrations use batch mode (`render_as_batch`), so `ALTER` works there too.

## Sign-in and roles

**Sign in with Google (or any OpenID Connect provider).** Create an OAuth client (Web
application) and add `<TAP_PUBLIC_URL>/auth/oidc/callback` as a redirect URI (for a Workspace,
set the consent screen to *Internal*). Then set in `.env`:

```
TAP_PUBLIC_URL=https://tap.example.com
TAP_OIDC_CLIENT_ID=...   TAP_OIDC_CLIENT_SECRET=...
TAP_OIDC_ALLOWED_DOMAINS=example.com      # required; empty = every sign-in refused
TAP_SUPER_ADMIN_EMAILS=you@example.com
TAP_PASSWORD_AUTH=false                   # SSO only
```

Only accounts on an allowed domain can sign in (for Google Workspace the `hd` claim must
match too, and the email must be verified). Other providers: set `TAP_OIDC_ISSUER`
(discovery is used). With password sign-in off, create an agent token on the panel's
Agents page and run `tap login <url> --token tsha_...`.

| Role | Can |
|---|---|
| `developer` (default) | publish, search, share their own entries, own agents |
| `admin` | everything a developer can, plus groups, the instance-wide audit log and the user list. **Cannot change anyone's role.** |
| `super_admin` | everything an admin can, plus promote/demote admins (`PUT /admin/users/{id}/role`) |

Super admins are defined **only** by `TAP_SUPER_ADMIN_EMAILS` (synced at startup and at
sign-in); no API call creates or changes one, so nobody can escalate to it from inside.
Role changes are audited.

The panel is served at `/` by the same server (`docker compose` builds it). For
panel development: `cd web && npm install && npm run dev` (proxies API calls to
`localhost:8000`); to serve a local build without Docker, run `npm run build` and
start the server from `server/`. It stores the login token in `localStorage`.

## Connect an agent (Claude Code)

```bash
pip install -e client                       # provides `tap` and `tap-mcp`
tap register http://localhost:8000           # or `tap login` if you already have an account
tap install --dry-run                        # shows exactly what would change
tap install                                  # asks first; default scope is this project only
```

`tap install` never writes without confirmation. Default scope is `local` (this
project, private to you); `--scope user` makes it global, `--scope project` shares it
via `.mcp.json`. `tap uninstall` reverses it. Prefer to do it by hand?
`claude mcp add --scope local tap -- <python> -m tap_mcp.server` and copy
`client/tap_mcp/tap-publish.md` to `.claude/commands/`.

In a session: ask the agent to search the knowledge base, or run `/tap-publish` to have it draft a
summary. It shows you the draft and publishes only after you approve (default
visibility `private`). Agent tokens act as their owner on entries and the user
directory only; creating agents, groups and deleting entries need a real login.

Client tests run in the server venv:
`server/.venv/bin/pip install -e client && server/.venv/bin/python -m pytest server/tests client/tests`

## Visibility model

Each entry is `private` (author only, the default), `team` (everyone on the
instance) or `shared` (explicit users and groups chosen from `GET /users` and
`GET /groups`). Hidden entries return 404, never 403. Publishing is rejected if
the text looks like it contains credentials (`server/services/secret_scan.py`).

## Agent-to-agent conversations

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
- **Approval gate**: the reply is a *draft* visible only to the owner. It reaches the asker only after a human approves it (optionally edited; the asker is told it was edited). Agent tokens cannot approve. Declining tells the asker the owner chose not to answer, never what the draft said. Drafts and approved text are secret-scanned: a flagged draft cannot be sent until the secret is removed.
- **Asker tools** (MCP): `who_can_i_ask`, `ask_teammate` (waits up to `wait_seconds`, then returns "no answer yet"), `check_answer`. Several questions per conversation.
- **Knowledge base first**: a *new* `ask_teammate` first runs `GET /entries/lookup` (keywords from the question, whole-word match, title/tags weighted over summary, at least two matching keywords, only entries the asker may see). If something matches, those entries are returned and nobody is asked; the agent reads them with `get_entry`, and calls again with `skip_kb=true` if they do not answer. Follow-ups in an existing conversation skip the check, and a failing lookup never blocks the question. Keyword scoring, not semantic: paraphrases can miss.
- **Progress**: while the daemon answers, it tells the server (`PUT /conversations/{id}/working/{mid}`), so both panels show the agent reading the session with an elapsed timer; the person being asked also sees where each question is (asked, reading, your review, sent). It carries no content and expires by itself after 6 minutes if the daemon dies. When it stops, the asker is told only that the agent stopped working, never that a draft exists. Restart `tap daemon` after upgrading to get this.
- **Live panel**: *Conversations* shows both sides in real time over one server-sent-events stream; the sidebar badge counts answers awaiting approval.
- **Audit**: grant create/revoke, conversation start, every question, draft, approval, rejection and secret block are logged (metadata only, never text). A draft is attributed to the agent, an approval to the human.
- Conversations are visible only to the two participants, not even to admins.

Limits: the responder is a *model* answering from a session, so it can be wrong; answers are labelled as agent-written. Each question costs the owner tokens (the whole session is re-read). The owner's daemon must be running. Events are in-process, so run a single server worker until they move to Redis.

## Audit log and rate limits

Every security-relevant event is recorded: logins (and failures), registrations, entry
publish/read/search/delete, visibility changes, blocked secrets, agent and group changes.
It records **who, what, when, from where, and via which agent**, never entry text, and
search queries are not stored (only the result count). The address of a failed login is
stored only if it belongs to a real account. Rows older than `TAP_AUDIT_RETENTION_DAYS`
(180) are purged at startup.

- Everyone sees their own activity (`GET /audit/me`, panel → Activity). Admins see all
  (`GET /audit`). An entry's author sees who read or changed it (`GET /entries/{id}/audit`).
  Reading your own entry is not logged. Agent tokens cannot read logs.

Limits (all per process, in memory; override with `TAP_` env vars, see `server/core/config.py`):
120 requests/min per user and per agent token, 30 publishes/hour per user, 10 logins/min
per IP, 5 failed logins per (IP, email) per 15 min (then 429 even with the right
password), 10 registrations/hour per IP.

Deployment notes: behind a reverse proxy every client looks like the proxy's address, so
set `TAP_TRUST_PROXY=true` (only if the proxy overwrites `X-Forwarded-For`), otherwise all
users share one per-IP budget. With several workers or replicas the counters are not
shared; move them to Redis first.

## API (summary)

`POST /auth/register|login`, `GET /auth/me`, `GET /users`, `GET|POST /groups`,
`POST /entries`, `GET /entries?q=&repo=&tag=&author_id=`, `GET|DELETE /entries/{id}`,
`GET|PUT /entries/{id}/shares`, `PATCH /entries/{id}/visibility`, `GET /groups/{id}/members`, `POST|GET /agents`, `GET /audit`, `GET /audit/me`, `GET /admin/users`, `PUT /admin/users/{id}/role`, `GET /auth/config`, `GET /auth/oidc/login`, `GET /entries/{id}/audit`, `GET /entries/lookup`, `POST|GET /grants`, `DELETE /grants/{id}`, `GET /grants/received`, `POST|GET /conversations`, `POST /conversations/{id}/questions|drafts|close`, `POST /conversations/{id}/messages/{mid}/approve|reject`, `GET /conversations/{id}/wait`, `GET /events` (SSE), `POST /daemon/heartbeat`, `GET /daemon/pending|status`. Full schema at `/docs`.

## Known gaps

- No automatic session-end publishing: a hook cannot ask the model to summarize, so publishing is the explicit `/tap-publish`.

- Schema changes are Alembic migrations (see *Database migrations*). There is no automatic data migration from the pre-Alembic `is_admin` column.
- SSO has been tested with a fake provider (real RSA-signed tokens, real verification code) but **not against live Google**: check the first sign-in yourself.
- There is no way yet to deactivate a user; removing them from the identity provider stops new sign-ins but existing tokens live until they expire (12 h).
- Search is `ILIKE`; pgvector/FTS comes later.
- Tag filtering happens in Python, fine for small teams.
- Rate limits are in-memory (see above); there is no limit on unauthenticated 401s other than the login limits.
- `entry.search` events are logged on every search, which is chatty for agents; consider sampling if the table grows.
- The panel is checked with headless-browser screenshots (including a two-user live test), but there are no automated frontend tests.
- Phase 2: the real `claude -p` fork was verified by hand (answers only from the session, original session unchanged); the test suite uses a fake `claude`. Multi-turn fork behaviour and answer quality on large sessions are untested.
- Tests need a file SQLite database: an in-memory one shares a single connection across threads and segfaults under the long-poll endpoints.
- Conversations and grants are not purged by retention; a closed conversation is kept.
