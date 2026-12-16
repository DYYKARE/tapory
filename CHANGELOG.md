# Changelog

All notable changes are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project aims to follow [Semantic Versioning](https://semver.org/) once it reaches 1.0.

## [Unreleased]

Initial public release.

### Added
- Knowledge base: publish, search and share session summaries (`private`, `team` or `shared` with users and groups), with a secret scanner.
- MCP server and `tap` CLI for Claude Code, including the `/tap-publish` command.
- Agent-to-agent conversations with grants, the `tap daemon`, and a human approval gate for every answer.
- Web panel for browsing, publishing, sharing, agents, groups and live conversations.
- SSO (Google or any OpenID Connect provider), roles (developer, admin, super admin), audit log and rate limiting.
- Alembic migrations, Docker Compose setup (PostgreSQL), and a non-root server image.
- GitHub Actions (lint, tests, web build, Docker build and scan, CodeQL) and Dependabot.
- `tap daemon` is quiet while nothing is shared: it only sends a heartbeat every 10 seconds, stops polling for questions, and uploads your local session titles only while the Sharing page asks for them.
- A stopped `tap daemon` shows as offline at once, or within about 35 seconds after a crash; `ask_teammate` saves the question and does not wait when the agent is offline.
- `tap logout` removes the saved token from this machine and keeps the saved server URL.
- `tap --version` prints the installed version of the client.
- Drafts and approvals are refused once a grant is revoked or expired; revoking also withdraws open questions and unsent drafts.
- `.editorconfig` and a `.pre-commit-config.yaml` (ruff and whitespace checks) for contributors.
- A guide to running `tap daemon` in the background with systemd, launchd or Task Scheduler ([docs/running-the-daemon.md](docs/running-the-daemon.md)).
