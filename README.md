<div align="center">

<img src="web/public/logo.svg" alt="tapshoulder logo" width="96" height="96" />

# tapshoulder

**A shared knowledge base for teams that work with coding agents.**
Publish what you learned in a session, search what your teammates learned, and let agents ask each other, with a human approving every answer.

[![CI](https://github.com/JamshidS/tapshoulder/actions/workflows/ci.yml/badge.svg)](https://github.com/JamshidS/tapshoulder/actions/workflows/ci.yml)
[![CodeQL](https://github.com/JamshidS/tapshoulder/actions/workflows/codeql.yml/badge.svg)](https://github.com/JamshidS/tapshoulder/actions/workflows/codeql.yml)
[![License: Apache 2.0](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)

</div>

---

## Why

Every Claude Code session produces decisions, dead ends and context that vanish when the terminal closes.
tapshoulder keeps them: sessions become searchable entries, and when the answer is not written down yet, you can "tap a teammate on the shoulder" through their agent without interrupting them.

## Features

- **Session knowledge base.** Publish a summary of a coding session with one command (`/tap-publish`); search by text, repo or tag.
- **Visibility you control.** Entries are `private` by default, or shared with the team, specific users or groups. Hidden entries return 404.
- **Agent-to-agent conversations.** Ask a teammate's agent a question; it answers from one session they chose to share, and **a human approves every answer** before it is sent.
- **Knowledge-base first.** Before bothering anyone, a question is matched against existing entries.
- **MCP server and CLI.** Works inside Claude Code through the [Model Context Protocol](https://modelcontextprotocol.io); `tap install` wires it up.
- **Web panel.** Browse, publish, manage sharing, agents, groups and live conversations.
- **Built for teams.** SSO (Google or any OpenID Connect provider), roles (developer, admin, super admin), an audit log that never stores entry text, rate limits, and a secret scanner that blocks credentials from being published.

## How it works

```
 Claude Code ──MCP──► tap-mcp ──HTTPS──► tapshoulder server ◄──HTTPS── web panel
                                              │   ▲
                                              ▼   │
                                  PostgreSQL / SQLite

 asker's agent ──ask_teammate──► server ──► owner's `tap daemon` ──► claude -p --resume <session> --fork-session
                                             ▲                         (tool-less fork, live session untouched)
                       asker ◄── answer ─────┴──── owner approves / edits / declines the draft in the panel
```

More detail in [docs/agent-conversations.md](docs/agent-conversations.md).

## Quick start

You need Docker with Compose, and Python 3.11+ for the client.

**1. Start the server** (PostgreSQL included):

```bash
git clone https://github.com/JamshidS/tapshoulder.git
cd tapshoulder
cp .env.example .env            # set TAP_JWT_SECRET (e.g. `openssl rand -hex 32`) and TAP_SUPER_ADMIN_EMAILS
docker compose up --build
```

Open <http://localhost:8000> for the web panel, or <http://localhost:8000/docs> for the API.

**2. Connect Claude Code:**

```bash
pip install ./client                      # provides the `tap` and `tap-mcp` commands
tap register http://localhost:8000        # or `tap login` if you already have an account
tap install                               # shows what changes and asks before writing
```

**3. Use it.** Ask your agent to search the knowledge base, or run `/tap-publish` at the end of a session. It shows you the draft and publishes only after you approve.

Full guide: [docs/connect-an-agent.md](docs/connect-an-agent.md).

## Configuration

All settings are environment variables prefixed with `TAP_` (or a `.env` file). The most important ones:

| Variable | Default | Purpose |
|---|---|---|
| `TAP_JWT_SECRET` | dev value | **Required in production.** Signs session tokens. |
| `TAP_DATABASE_URL` | `sqlite:///./tap.db` | Use PostgreSQL for anything beyond a demo. |
| `TAP_SUPER_ADMIN_EMAILS` | empty | Comma separated. The only way to become a super admin. |
| `TAP_PASSWORD_AUTH` | `true` | Set `false` for SSO-only deployments. |
| `TAP_ALLOW_REGISTRATION` | `true` | Allow self-service sign-up. |
| `TAP_PUBLIC_URL` | `http://localhost:8000` | Used to build the OIDC redirect URI. |
| `TAP_OIDC_CLIENT_ID` / `_CLIENT_SECRET` / `_ALLOWED_DOMAINS` | empty | Enable SSO; see [docs/authentication.md](docs/authentication.md). |
| `TAP_TRUST_PROXY` | `false` | Set `true` only behind a proxy that overwrites `X-Forwarded-For`. |
| `TAP_AUDIT_RETENTION_DAYS` | `180` | How long audit rows are kept. |

The complete list lives in [`server/core/config.py`](server/core/config.py).

## Development

```bash
# Server (modules are top-level, so run from server/)
cd server
python -m venv .venv && .venv/bin/pip install -e '.[dev]' -e ../client
.venv/bin/uvicorn main:app --reload        # http://localhost:8000
.venv/bin/python -m pytest

# Client tests
cd ../client && ../server/.venv/bin/python -m pytest

# Web panel (proxies API calls to localhost:8000)
cd ../web && npm ci && npm run dev

# Lint
ruff check .
```

Schema changes are Alembic migrations, see [docs/database-migrations.md](docs/database-migrations.md).

```
client/tap_mcp/      MCP server, `tap` CLI, daemon, /tap-publish command
server/main.py       FastAPI app
server/api/          routers and dependencies
server/auth/         OIDC and roles
server/core/         config, db, migrations runner, rate limiting, security
server/migrations/   Alembic environment and versions
server/services/     audit, broker, chat, lookup, secret scan
web/                 React panel (Vite + TypeScript)
docs/                documentation
```

## Documentation

| | |
|---|---|
| [Connect an agent](docs/connect-an-agent.md) | Install the MCP server, publish and search, visibility model |
| [Sign-in and roles](docs/authentication.md) | SSO setup, roles and permissions |
| [Agent-to-agent conversations](docs/agent-conversations.md) | Grants, the daemon, the approval gate |
| [Audit log and rate limits](docs/audit-and-rate-limits.md) | What is recorded, limits, deployment notes |
| [Database migrations](docs/database-migrations.md) | Alembic workflow |
| [API summary](docs/api.md) | Endpoints (full schema at `/docs`) |
| [Known limitations](docs/known-limitations.md) | What is not done yet |

## Status

tapshoulder is **early-stage software** (0.x). The core flows are implemented and tested, but the API and data model may still change. SSO has been tested against a fake provider with real signed tokens, not yet against live Google. Please read [Known limitations](docs/known-limitations.md) before deploying it for a team.

## Security

Please do not open public issues for vulnerabilities. See [SECURITY.md](SECURITY.md) for how to report them privately.

## Contributing

Contributions are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) and the [Code of Conduct](CODE_OF_CONDUCT.md) first.

## License

[Apache License 2.0](LICENSE)
