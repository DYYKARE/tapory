# Audit log and rate limits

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
