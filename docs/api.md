# API summary

`POST /auth/register|login`, `GET /auth/me`, `GET /users`, `GET|POST /groups`,
`POST /entries`, `GET /entries?q=&repo=&tag=&author_id=`, `GET|DELETE /entries/{id}`,
`GET|PUT /entries/{id}/shares`, `PATCH /entries/{id}/visibility`, `GET /groups/{id}/members`, `POST|GET /agents`, `GET /audit`, `GET /audit/me`, `GET /admin/users`, `PUT /admin/users/{id}/role`, `GET /auth/config`, `GET /auth/oidc/login`, `GET /entries/{id}/audit`, `GET /entries/lookup`, `POST|GET /grants`, `DELETE /grants/{id}`, `GET /grants/received`, `POST|GET /conversations`, `POST /conversations/{id}/questions|drafts|close`, `POST /conversations/{id}/messages/{mid}/approve|reject`, `GET /conversations/{id}/wait`, `GET /events` (SSE), `POST|DELETE /daemon/heartbeat` (DELETE: the daemon is stopping, shown offline at once), `GET /daemon/pending|status`. Full schema at `/docs`.
