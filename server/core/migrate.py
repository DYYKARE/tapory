"""Interim schema upgrades until Alembic is introduced. Idempotent."""

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine



def ensure_schema(engine: Engine) -> None:
    insp = inspect(engine)
    if "users" not in insp.get_table_names():
        return
    cols = {c["name"] for c in insp.get_columns("users")}
    with engine.begin() as conn:
        if "role" not in cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN role VARCHAR(20) NOT NULL DEFAULT 'developer'"))
        if "is_admin" in cols:
            conn.execute(text("ALTER TABLE users DROP COLUMN is_admin"))
