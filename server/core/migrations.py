"""Applies Alembic migrations at startup (`alembic` CLI works too: `alembic upgrade head`)."""

from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect
from sqlalchemy.engine import Engine

INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def run_migrations(engine: Engine) -> None:
    cfg = Config(str(INI))
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        tables = set(inspect(conn).get_table_names())
        if "users" in tables and "alembic_version" not in tables:
            # Created by the pre-Alembic `create_all`: it already matches the baseline.
            command.stamp(cfg, "head")
        else:
            command.upgrade(cfg, "head")
