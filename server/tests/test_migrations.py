import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

import models  # noqa: F401
from core.db import Base
from core.migrations import run_migrations


@pytest.fixture()
def eng(tmp_path):
    e = create_engine(f"sqlite:///{tmp_path / 'm.db'}")
    yield e
    e.dispose()


def _version(e):
    with e.connect() as c:
        return c.exec_driver_sql("SELECT version_num FROM alembic_version").scalar()


def test_fresh_database_gets_every_table_and_is_idempotent(eng):
    run_migrations(eng)
    run_migrations(eng)
    tables = set(inspect(eng).get_table_names())
    assert set(Base.metadata.tables) <= tables and _version(eng) == "0001"


def test_migrations_match_the_models(eng):
    """Fails when a model changes without a new migration (run `alembic revision --autogenerate`)."""
    run_migrations(eng)
    with eng.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c), Base.metadata)
    assert diff == []


def test_database_made_by_create_all_is_stamped_not_recreated(eng):
    Base.metadata.create_all(eng)
    run_migrations(eng)
    assert _version(eng) == "0001"
