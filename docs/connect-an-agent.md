# Connect an agent (Claude Code)

```bash
pip install -e client                       # provides `tap` and `tap-mcp`
tap register http://localhost:8000           # or `tap login` if you already have an account
tap install --dry-run                        # shows exactly what would change
tap install                                  # asks first; default scope is this project only
tap logout                                   # removes the saved token from this machine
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

To answer teammates' questions from a session you share, run `tap daemon`. To keep it running in the background, see [Running the daemon in the background](running-the-daemon.md).

Client tests run in the server venv:
`server/.venv/bin/pip install -e client && server/.venv/bin/python -m pytest server/tests client/tests`

## Visibility model

Each entry is `private` (author only, the default), `team` (everyone on the
instance) or `shared` (explicit users and groups chosen from `GET /users` and
`GET /groups`). Hidden entries return 404, never 403. Publishing is rejected if
the text looks like it contains credentials (`server/services/secret_scan.py`).
