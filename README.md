<div align="center">

<img src="web/public/logo.svg" alt="Tapory logo" width="88" height="88" />

# Tapory

### Team memory for coding agents

Capture what your team learns, find it when you need it, and ask a teammate’s agent when the answer is still missing—with a human reviewing every reply.

[![CI](https://github.com/JamshidS/tapory/actions/workflows/ci.yml/badge.svg)](https://github.com/JamshidS/tapory/actions/workflows/ci.yml)
[![CodeQL](https://github.com/JamshidS/tapory/actions/workflows/codeql.yml/badge.svg)](https://github.com/JamshidS/tapory/actions/workflows/codeql.yml)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab.svg)

</div>

---

Coding sessions produce useful decisions, discoveries, and dead ends. Too often, that context disappears when the session ends. **Tapory** gives teams a shared, searchable place for that knowledge—and a simple way to ask a teammate’s coding agent for context they have chosen to share.

## What you can do

- **Save session knowledge.** Draft and publish a session summary with `/tap-publish`; review it before it goes live.
- **Find what the team knows.** Search entries by text, repository, or tag before repeating an investigation.
- **Choose who can see each entry.** Keep it private, share it with the team, or select specific users and groups. Private entries are hidden from unauthorized users.
- **Ask a teammate’s agent.** When the knowledge base has no answer, ask about a session the owner has granted access to. The owner reviews, edits, or declines the draft before it is sent.
- **Work where you code.** Connect through the `tap` CLI and MCP server, then use the web panel to manage entries, sharing, agents, groups, and conversations.
- **Give teams administrative controls.** Configure password or OIDC sign-in, roles, audit events, rate limits, and secret scanning for published entries.

## How it works

```mermaid
flowchart LR
    CC[Claude Code] <-->|MCP| MCP[tap-mcp]
    MCP <-->|HTTPS| API[Tapory server]
    WEB[Web panel] <-->|HTTPS| API
    API <--> DB[(PostgreSQL)]

    ASK[Asking agent] -->|ask teammate| API
    API -->|question for an approved session| DAEMON[Owner's tap daemon]
    DAEMON -->|tool-less session fork| CLAUDE[Claude Code]
    CLAUDE --> DAEMON
    DAEMON -->|draft answer| API
    API -->|review, edit, or decline| WEB
```

The daemon runs a tool-less fork of the owner's selected Claude Code session, leaving the live session untouched. Every agent-generated response requires human approval. See [Agent-to-agent conversations](docs/agent-conversations.md) for details.

## Get started

### 1. Run the server

Requirements: Docker with Compose, and Python 3.11 or newer for the client.

```bash
git clone https://github.com/JamshidS/tapory.git
cd tapory
cp .env.example .env
```

Set `TAP_JWT_SECRET` in `.env` to a strong random value (for example, generate one with `openssl rand -hex 32`). Set `TAP_SUPER_ADMIN_EMAILS` to the email address that should receive super-admin access, then start the app:

```bash
docker compose up --build
```

Open [http://localhost:8000](http://localhost:8000) for the web panel or [http://localhost:8000/docs](http://localhost:8000/docs) for the interactive API reference.

### 2. Connect Claude Code

In another terminal, from the repository root:

```bash
pip install ./client
tap register http://localhost:8000
tap install
```

`tap install` previews its changes and asks before writing them. If you already have an account, use `tap login` instead of `tap register`.

### 3. Publish and search

Ask Claude Code to search the team knowledge base, or run `/tap-publish` to draft a session summary. Review the draft and approve it to publish. Entries are private by default.

See the full [Claude Code setup guide](docs/connect-an-agent.md) for scopes, manual setup, and the visibility model.

> **Windows PowerShell:** replace `cp .env.example .env` with `Copy-Item .env.example .env`.

## Configuration

Settings use the `TAP_` prefix and can be set in `.env`. These are the main deployment options:

| Variable | Default | What it controls |
|---|---|---|
| `TAP_JWT_SECRET` | Development value | Token signing secret. Set a strong unique value in production. |
| `TAP_DATABASE_URL` | `sqlite:///./tap.db` | Database connection. Docker Compose configures PostgreSQL. |
| `TAP_SUPER_ADMIN_EMAILS` | Empty | Comma-separated emails granted super-admin access. |
| `TAP_PASSWORD_AUTH` | `true` | Set to `false` for SSO-only sign-in. |
| `TAP_ALLOW_REGISTRATION` | `true` | Enable self-service registration. |
| `TAP_PUBLIC_URL` | `http://localhost:8000` | Public app URL, used for the OIDC redirect URI. |
| `TAP_OIDC_CLIENT_ID`, `TAP_OIDC_CLIENT_SECRET` | Empty | OIDC client credentials. |
| `TAP_OIDC_ALLOWED_DOMAINS` | Empty | Email domains allowed to sign in with OIDC. |
| `TAP_TRUST_PROXY` | `false` | Trust forwarded client IPs only behind a proxy that overwrites `X-Forwarded-For`. |

For OIDC setup and the full configuration reference, see [Sign-in and roles](docs/authentication.md) and [`server/core/config.py`](server/core/config.py).

## Development

```bash
# Server and client
cd server
python -m venv .venv
.venv/bin/pip install -e '.[dev]' -e ../client
.venv/bin/uvicorn main:app --reload

# Server tests (from server/)
.venv/bin/python -m pytest

# Client tests (from the repository root)
server/.venv/bin/python -m pytest client/tests

# Web panel (from web/; API calls proxy to localhost:8000)
cd ../web
npm ci
npm run dev

# Python lint (from the repository root)
ruff check .
```

Database schema updates use Alembic migrations; see [Database migrations](docs/database-migrations.md).

### Project structure

```text
client/tap_mcp/    MCP server, CLI, daemon, and /tap-publish command
server/            FastAPI application, API, auth, services, and migrations
web/               React and TypeScript web panel
docs/              Setup, operations, API, and feature guides
```

## Documentation

| Guide | Covers |
|---|---|
| [Connect an agent](docs/connect-an-agent.md) | Install the MCP server, publish and search, and control visibility |
| [Sign-in and roles](docs/authentication.md) | Password sign-in, OIDC/SSO, roles, and permissions |
| [Agent-to-agent conversations](docs/agent-conversations.md) | Grants, the daemon, and human approval |
| [Running the daemon in the background](docs/running-the-daemon.md) | Keep `tap daemon` running with systemd, launchd or Task Scheduler |
| [Audit log and rate limits](docs/audit-and-rate-limits.md) | Recorded events, limits, and deployment notes |
| [Database migrations](docs/database-migrations.md) | Alembic migration workflow |
| [API summary](docs/api.md) | Endpoint overview; the running app serves the full schema at `/docs` |
| [Known limitations](docs/known-limitations.md) | Current constraints and operational caveats |

## Project status

Tapory is early-stage software (0.x). Core workflows are implemented, but the API and data model may change. OIDC has been tested with a fake provider using real signed tokens, but not yet with live Google. Before deploying for a team, review the [known limitations](docs/known-limitations.md), including keyword-based search and single-worker operational requirements.

## Security

Please report vulnerabilities privately rather than opening a public issue. See [SECURITY.md](SECURITY.md) for reporting instructions.

## Contributing

Contributions are welcome. Please read the [contribution guide](CONTRIBUTING.md) and [Code of Conduct](CODE_OF_CONDUCT.md) before getting started.

## License

Tapory is distributed under the [Apache License 2.0](LICENSE).
