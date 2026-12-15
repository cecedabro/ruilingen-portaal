"""The one-off move from the old SQLite file to Postgres (`python -m app.cli migrate-from-sqlite`).

Until December 2026 Ruilingen kept everything in one SQLite file. This copies that file into an
empty Postgres database that is already at the baseline migration, in one transaction: either
everything arrives, or nothing does. It refuses a file at another schema version than the last
SQLite one (migrations/sqlite-archive/) and a database that already has data. Afterwards it
compares the row count of every table. The SQLite file is only read, so it stays the way back.

SQLite stores times as naive UTC text, dates as text and booleans as 0/1; each value is turned
into what the Postgres column expects. SQLite doesn't enforce text lengths or every constraint,
so a value Postgres refuses stops the whole copy with the database's error: fix that row in a
copy of the file and run it again.
"""

import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Boolean, Date, DateTime, Engine, TypeDecorator, func, insert, select, text

from app import models  # noqa: F401  (registers the tables on Base.metadata)
from app.db import Base

LAST_SQLITE_REVISION = "53d9470c29e7"
NEW_TABLES = {"login_failures"}  # didn't exist in SQLite; starts empty


class MoveError(Exception):
    """The move can't start (wrong file, wrong version, database not empty)."""


def _open(db_file: Path) -> sqlite3.Connection:
    if not db_file.is_file():
        raise MoveError(f"{db_file} bestaat niet")
    return sqlite3.connect(f"file:{db_file}?mode=ro", uri=True)  # read-only: never changed


def _tables():
    return [t for t in Base.metadata.sorted_tables if t.name not in NEW_TABLES]  # parents first


def _convert(column, value):
    if value is None:
        return None
    kind = column.type.impl if isinstance(column.type, TypeDecorator) else column.type
    if isinstance(kind, DateTime):
        return datetime.fromisoformat(value).replace(tzinfo=UTC)
    if isinstance(kind, Date):
        return date.fromisoformat(value[:10])
    if isinstance(kind, Boolean):
        return bool(value)
    return value


def copy(db_file: Path, engine: Engine) -> dict[str, int]:
    """Copy every table; returns the number of rows per table."""
    src = _open(db_file)
    try:
        version = src.execute("select version_num from alembic_version").fetchone()
        if version is None or version[0] != LAST_SQLITE_REVISION:
            raise MoveError(
                f"het SQLite-bestand staat op versie {version and version[0]}, "
                f"verwacht {LAST_SQLITE_REVISION}: draai eerst de laatste SQLite-release"
            )
        counts = {}
        with engine.begin() as dst:
            for table in Base.metadata.sorted_tables:
                if dst.scalar(select(func.count()).select_from(table)):
                    raise MoveError(f"de database is niet leeg (tabel {table.name})")
            for table in _tables():
                src_columns = [r[1] for r in src.execute(f'pragma table_info("{table.name}")')]
                unknown = set(src_columns) - set(table.columns.keys())
                if unknown:
                    raise MoveError(f"{table.name} heeft onbekende kolommen: {sorted(unknown)}")
                quoted = ", ".join(f'"{c}"' for c in src_columns)
                rows = src.execute(f'select {quoted} from "{table.name}"').fetchall()
                values = [
                    {c: _convert(table.c[c], v) for c, v in zip(src_columns, row, strict=True)}
                    for row in rows
                ]
                if values:
                    dst.execute(insert(table), values)
                counts[table.name] = len(values)
                if "id" in table.c and table.c.id.autoincrement:
                    # The next new row continues after the highest copied id.
                    dst.execute(
                        text(
                            f"select setval(pg_get_serial_sequence('{table.name}', 'id'), "
                            f'coalesce(max(id), 1), max(id) is not null) from "{table.name}"'
                        )
                    )
        return counts
    finally:
        src.close()


def verify(db_file: Path, engine: Engine) -> list[str]:
    """Tables whose row count differs between the file and the database (empty = all equal)."""
    src = _open(db_file)
    try:
        problems = []
        with engine.connect() as dst:
            for table in _tables():
                before = src.execute(f'select count(*) from "{table.name}"').fetchone()[0]
                after = dst.scalar(select(func.count()).select_from(table))
                if before != after:
                    problems.append(f"{table.name}: {before} in SQLite, {after} in Postgres")
        return problems
    finally:
        src.close()
