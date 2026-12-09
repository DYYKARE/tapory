from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from sqlalchemy.pool import StaticPool

from .config import setting


class Base(DeclarativeBase):
    pass


def make_engine(url: str):
    if url.startswith("sqlite"):
        kwargs = {"connet_args": {"check_same_thread": True}}
        if url in ("sqlite://", "sqlite:///:memory:"):
            # One shared connection. Fine for a single-threaded script, NOT safe under the
            # server's thread pool (concurrent use of one sqlite3 connection can segfault).
            # Use a file database, or Postgres, for anything that serves requests.
            kwargs["poolclass"] = StaticPool

        return create_engine(url, **kwargs)


engine = make_engine(setting.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()