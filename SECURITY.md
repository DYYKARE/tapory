# Security policy

## Supported versions

tapshoulder is pre-1.0. Only the latest release (or the `master` branch) receives security fixes.

## Reporting a vulnerability

**Please do not open a public issue.** Report it privately through GitHub:
<https://github.com/JamshidS/tapshoulder/security/advisories/new>

Include what you found, how to reproduce it, and the impact you expect. You will get an acknowledgement within a few days, and we will keep you updated until it is fixed. We are happy to credit you in the release notes if you wish.

## Scope

In scope: the server (`server/`), the client and MCP server (`client/`), the web panel (`web/`), and the Docker setup. Areas we care about most:

- authentication, roles and privilege escalation (only `TAP_SUPER_ADMIN_EMAILS` may create super admins),
- visibility rules (hidden entries must return 404) and conversation privacy,
- the human approval gate for agent answers,
- the secret scanner and the audit log (which must never contain entry text),
- the tool-less fork the daemon uses to answer questions.

## Deploying safely

- Set a real `TAP_JWT_SECRET` (`openssl rand -hex 32`). The server refuses to start with a placeholder secret on a non-SQLite database.
- Use PostgreSQL, put the server behind HTTPS, and set `TAP_TRUST_PROXY=true` only when your proxy overwrites `X-Forwarded-For`.
- Prefer SSO with `TAP_OIDC_ALLOWED_DOMAINS` set, and `TAP_PASSWORD_AUTH=false`.
- Rate limits and event delivery are in-process: run a single server worker until they move to shared storage.
- Never commit `.env`.

See also [Known limitations](docs/known-limitations.md).
