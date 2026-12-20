"""The one-off move from the old SQLite file to Postgres (`python -m app.cli migrate-from-sqlite`).

Until December 2026 Ruilingen kept everything in one SQLite file. This copies that file into an
empty Postgres database that is already at the baseline migration, in one transaction: either
everything arrives, or nothing does. It refuses a file at another schema version than the last
SQLite one (migrations/sqlite-archive/) and a database that already has data. Afterwards it
compares every table: the row count, then every value of every row.

The SQLite file is never touched, so it stays the way back: it's copied (with its `-wal` file,
if the app didn't shut down cleanly) to a temporary folder (`/tmp` in the Job) and read from
there. Opening it in place doesn't work on a read-only volume: SQLite wants to create its
`-shm`/journal files next to the database, even just to read, and "immutable" mode would
silently skip whatever is still in the `-wal` file.

SQLite stores times as naive UTC text, dates as text and booleans as 0/1; each value is turned
into what the Postgres column expects. SQLite doesn't enforce text lengths or every constraint,
so a value Postgres refuses stops the whole copy with the database's error: fix that row in a
copy of the file and run it again.
"""

import shutil
import sqlite3
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from sqlalchemy import Boolean, Date, DateTime, Engine, TypeDecorator, func, insert, select, text

from app import models  # noqa: F401  (registers the tables on Base.metadata)
from app.db import Base

LAST_SQLITE_REVISION = "53d9470c29e7"
NEW_TABLES = {"login_failures"}  # didn't exist in SQLite; starts empty


class MoveError(Exception):
    """The move can't start (wrong file, wrong version, database not empty)."""


@contextmanager
def _open(db_file: Path) -> Iterator[sqlite3.Connection]:
    """A connection to a private copy of the file (see the module docstring)."""
    if not db_file.is_file():
        raise MoveError(f"{db_file} bestaat niet")
    with tempfile.TemporaryDirectory(prefix="sqlite-move-") as work:
        private = Path(work) / db_file.name
        shutil.copyfile(db_file, private)
        wal = db_file.with_name(db_file.name + "-wal")
        if wal.is_file():  # the last changes: SQLite applies them when it opens the copy
            shutil.copyfile(wal, private.with_name(private.name + "-wal"))
        src = sqlite3.connect(private)
        try:
            yield src
        finally:
            src.close()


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
    with _open(db_file) as src:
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


def verify(db_file: Path, engine: Engine) -> list[str]:
    """Differences between the file and the database (empty = identical): per table the row
    count, then every value of every row, compared by primary key after the same conversion the
    copy does. Catches a wrong conversion, not just a missing row."""
    with _open(db_file) as src:
        problems = []
        with engine.connect() as dst:
            for table in _tables():
                before = src.execute(f'select count(*) from "{table.name}"').fetchone()[0]
                after = dst.scalar(select(func.count()).select_from(table))
                if before != after:
                    problems.append(f"{table.name}: {before} in SQLite, {after} in Postgres")
                    continue
                problems += _value_differences(src, dst, table)
        return problems


_MAX_REPORTED = 5  # per table; enough to see what's wrong without flooding the log


def _value_differences(src: sqlite3.Connection, dst, table) -> list[str]:
    src_columns = [r[1] for r in src.execute(f'pragma table_info("{table.name}")')]
    key = [c.name for c in table.primary_key.columns]
    quoted = ", ".join(f'"{c}"' for c in src_columns)
    old = {}
    for row in src.execute(f'select {quoted} from "{table.name}"'):
        values = {c: _convert(table.c[c], v) for c, v in zip(src_columns, row, strict=True)}
        old[tuple(values[k] for k in key)] = values
    new = {}
    for row in dst.execute(select(*(table.c[c] for c in src_columns))).mappings():
        new[tuple(row[k] for k in key)] = dict(row)
    problems = []
    for pk in sorted(old.keys() | new.keys(), key=repr):
        a, b = old.get(pk), new.get(pk)
        if a is None or b is None:
            where = "SQLite" if b is None else "Postgres"
            problems.append(f"{table.name} {pk}: alleen in {where}")
        else:
            for column in src_columns:
                if a[column] != b[column]:
                    problems.append(
                        f"{table.name} {pk} {column}: {a[column]!r} in SQLite, "
                        f"{b[column]!r} in Postgres"
                    )
        if len(problems) >= _MAX_REPORTED:
            problems.append(f"{table.name}: (meer verschillen niet getoond)")
            break
    return problems
