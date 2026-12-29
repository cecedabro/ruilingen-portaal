"""Database engine and sessions.

One Postgres database (a separate `ruilingen-db` pod in production; `docker compose up db`
locally). Each request gets its own Session via the `get_db` dependency. Plain reads run in
Postgres's default READ COMMITTED; every change goes through `services.transaction.run_write`,
which runs it SERIALIZABLE and retries it when Postgres reports a conflict.
"""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

# Postgres advisory lock ids: work that only one pod may do at a time.
MIGRATIONS_LOCK = 7_200_001  # migrations/env.py
CLEANUP_LOCK = 7_200_002  # services/housekeeping.py

# Per pod. main.py lets no more requests in at once than fit in here.
MAX_CONNECTIONS = 15


class Base(DeclarativeBase):
    pass


def make_engine(url: str) -> Engine:
    # pool_pre_ping: a connection the database dropped (restart, idle timeout) is replaced
    # instead of failing the next request. Small pool: one app process per pod, 2 pods.
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=MAX_CONNECTIONS - 5)


engine = make_engine(get_settings().database_url)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
