# Sign-in and roles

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
