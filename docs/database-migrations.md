# Database migrations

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
