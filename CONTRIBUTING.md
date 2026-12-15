# Contributing to Tapory

Thanks for your interest! Bug reports, ideas and pull requests are all welcome.

## Ground rules

- Be kind: see the [Code of Conduct](CODE_OF_CONDUCT.md).
- **Security issues go through [SECURITY.md](SECURITY.md), not public issues.**
- For anything bigger than a small fix, open an issue first so we can agree on the approach before you invest time.

## Development setup

```bash
git clone https://github.com/JamshidS/tapory.git
cd tapory

# Server + client (Python 3.11+); the server's modules are top-level, so run from server/
cd server
python -m venv .venv
.venv/bin/pip install -e '.[dev]' -e ../client ruff
.venv/bin/python -m pytest                 # server tests
cd ../client && ../server/.venv/bin/python -m pytest

# Web panel (Node 22+)
cd ../web && npm ci && npm run dev
```

On Windows use `.venv\Scripts\` instead of `.venv/bin/`.

## Before you open a pull request

```bash
ruff check .                               # lint (config in ruff.toml)
(cd server && python -m pytest)
(cd client && python -m pytest)
(cd web && npx tsc --noEmit && npm run build)
```

CI runs the same checks plus a Docker build.

To run the lint and whitespace checks on every commit, install the hooks in `.pre-commit-config.yaml` once:

```bash
pip install pre-commit && pre-commit install
pre-commit run --all-files                 # check the whole repository
```

`.editorconfig` sets the indentation and line endings most editors pick up on their own (4 spaces for Python, 2 for everything else).

- **Add or update tests** for behaviour changes. Server tests use a file-based SQLite database on purpose (an in-memory one is not safe under the thread pool).
- **Schema changes need an Alembic migration**: `cd server && alembic revision --autogenerate -m "what changed"`, then review the generated file. `tests/test_migrations.py` fails if models and migrations drift.
- **Keep the privacy model intact.** The audit log must never store entry text or search queries; conversation text is visible only to its two participants; agent answers always pass through human approval.
- Keep pull requests focused; one logical change per PR. Update the docs in `docs/` when behaviour changes.

## Commit messages

Short, imperative, and conventional where it helps: `feat: ...`, `fix: ...`, `docs: ...`, `refactor: ...`, `test: ...`.

## Licensing

By contributing you agree that your contribution is licensed under the [Apache License 2.0](LICENSE).
