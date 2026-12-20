"""Migrations on a real Postgres, and the one-off move from the old SQLite file.

Each test gets its own scratch database next to the test database (the test user may create
databases: the compose and CI Postgres users are superusers)."""

import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from app.db import engine as test_engine
from app.models import Listing, User
from app.services import sqlite_move

ROOT = Path(__file__).parent.parent


@pytest.fixture
def scratch_url():
    url = make_url(str(test_engine.url.render_as_string(hide_password=False)))
    name = f"{url.database}_scratch"
    admin = create_engine(url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        conn.exec_driver_sql(f'CREATE DATABASE "{name}"')
    yield url.set(database=name).render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.exec_driver_sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
    admin.dispose()


def alembic(url: str, *args: str) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=ROOT,
        env={"DATABASE_URL": url, "PATH": ""},
        check=True,
        capture_output=True,
        text=True,
    )
    return done.stdout + done.stderr


def test_baseline_builds_the_schema_the_models_describe_and_goes_back(scratch_url):
    alembic(scratch_url, "upgrade", "head")
    assert "No new upgrade operations detected" in alembic(scratch_url, "check")
    alembic(scratch_url, "downgrade", "base")
    alembic(scratch_url, "upgrade", "head")


def old_sqlite_file(path: Path, version: str = sqlite_move.LAST_SQLITE_REVISION) -> Path:
    """A small SQLite file as the last SQLite release left it: WAL mode, naive UTC text times,
    text dates, 0/1 booleans."""
    con = sqlite3.connect(path)
    con.executescript(
        """
        create table alembic_version (version_num varchar(32) not null);
        create table users (id integer primary key, email varchar(254), name varchar(80),
            is_admin boolean, is_active boolean, email_notifications boolean,
            session_epoch integer, created_at datetime, keep_deals_days integer,
            keep_read_days integer, start_page varchar(12), help_seen boolean);
        create table listings (id integer primary key, kind varchar(10), user_id integer,
            date date, start varchar(5), "end" varchar(5), note text, status varchar(10),
            mode varchar(5), created_at datetime, closed_at datetime);
        create table reactions (id integer primary key, listing_id integer, user_id integer,
            status varchar(10), created_at datetime);
        create table notifications (id integer, user_id integer, text text, link varchar(200),
            created_at datetime, read_at datetime, about_date date);
        create table app_settings (key varchar(40) primary key, value text);
        create table hidden_deals (user_id integer, listing_id integer);
        create table invite_links (id integer primary key, code varchar(40), label varchar(60),
            role varchar(10), is_main boolean, max_uses integer, uses integer,
            expires_at datetime, revoked_at datetime, created_by_id integer, created_at datetime);
        create table login_tokens (id integer primary key, user_id integer,
            token_hash varchar(64), email varchar(254), created_at datetime,
            expires_at datetime, used_at datetime);
        """
    )
    con.execute("insert into alembic_version values (?)", (version,))
    con.executemany(
        "insert into users values (?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                1,
                "eva@voorbeeld.nl",
                "Eva Voorbeeld",
                1,
                1,
                1,
                0,
                "2026-11-01 09:30:00.000000",
                0,
                7,
                "aangeboden",
                1,
            ),
            (7, None, "Sam Voorbeeld", 0, 1, 0, 2, "2026-11-02 10:00:00", None, None, "mijn", 0),
        ],
    )
    con.execute(
        "insert into listings values (3,'offer',7,'2026-12-20','18:00','23:00','',"
        "'taken','give','2026-12-01 12:00:00','2026-12-02 08:15:00.123456')"
    )
    con.execute("insert into reactions values (1,3,1,'accepted','2026-12-01 13:00:00')")
    con.execute("insert into app_settings values ('halls','Zaal A;Zaal B')")
    con.execute("insert into hidden_deals values (1,3)")
    con.commit()
    con.execute("pragma journal_mode=wal")  # like the old app's file (app/db.py set WAL)
    con.close()
    return path


def test_moving_from_sqlite_keeps_every_row_and_value(scratch_url, tmp_path):
    alembic(scratch_url, "upgrade", "head")
    target = create_engine(scratch_url)
    old = old_sqlite_file(tmp_path / "ruilingen.db")

    counts = sqlite_move.copy(old, target)
    assert counts["users"] == 2 and counts["listings"] == 1 and counts["hidden_deals"] == 1
    assert sqlite_move.verify(old, target) == []

    with target.connect() as db:
        eva = db.execute(select(User).where(User.id == 1)).one()
        assert eva.is_admin is True and eva.help_seen is True
        assert eva.created_at == datetime(2026, 11, 1, 9, 30, tzinfo=UTC)
        shift = db.execute(select(Listing)).one()
        assert shift.closed_at == datetime(2026, 12, 2, 8, 15, 0, 123456, tzinfo=UTC)
        assert str(shift.date) == "2026-12-20"
    with target.begin() as db:  # new rows continue after the highest copied id
        db.execute(
            User.__table__.insert().values(
                name="Nieuw",
                created_at=datetime.now(UTC),
                is_admin=False,
                is_active=True,
                email_notifications=True,
                session_epoch=0,
            )
        )
        assert db.scalar(select(User.id).where(User.name == "Nieuw")) == 8
    target.dispose()


def test_the_check_catches_a_changed_value_not_just_a_missing_row(scratch_url, tmp_path):
    alembic(scratch_url, "upgrade", "head")
    target = create_engine(scratch_url)
    old = old_sqlite_file(tmp_path / "ruilingen.db")
    sqlite_move.copy(old, target)
    assert sqlite_move.verify(old, target) == []

    with target.begin() as db:  # what a wrong conversion would look like
        db.execute(text("update users set is_admin = false where id = 1"))
        db.execute(text("update listings set closed_at = closed_at + interval '1 hour'"))
    problems = sqlite_move.verify(old, target)
    assert any(p.startswith("users (1,) is_admin: True in SQLite") for p in problems), problems
    assert any(p.startswith("listings ") and "closed_at" in p for p in problems), problems
    target.dispose()


def test_the_move_refuses_a_wrong_version_or_a_database_with_data(scratch_url, tmp_path):
    alembic(scratch_url, "upgrade", "head")
    target = create_engine(scratch_url)
    with pytest.raises(sqlite_move.MoveError, match="versie"):
        sqlite_move.copy(old_sqlite_file(tmp_path / "old.db", "6e7157523f57"), target)

    good = old_sqlite_file(tmp_path / "good.db")
    sqlite_move.copy(good, target)
    with pytest.raises(sqlite_move.MoveError, match="niet leeg"):
        sqlite_move.copy(good, target)
    target.dispose()


def test_the_move_reads_a_file_on_a_read_only_volume(scratch_url, tmp_path):
    """In the Job the old volume is mounted read-only: SQLite can't create its -shm/journal
    files next to the database there, so the move must read a private copy."""
    alembic(scratch_url, "upgrade", "head")
    target = create_engine(scratch_url)
    volume = tmp_path / "old"
    volume.mkdir()
    old = old_sqlite_file(volume / "ruilingen.db")
    old.chmod(0o444)
    volume.chmod(0o555)
    try:
        assert sqlite_move.copy(old, target)["users"] == 2
        assert sqlite_move.verify(old, target) == []
        assert sorted(p.name for p in volume.iterdir()) == ["ruilingen.db"]  # nothing written
    finally:
        volume.chmod(0o755)
    target.dispose()


def test_the_move_includes_changes_still_in_the_wal_file(scratch_url, tmp_path):
    """The old app ran SQLite in WAL mode. If it didn't shut down cleanly, the last changes are
    only in ruilingen.db-wal; they must arrive too."""
    alembic(scratch_url, "upgrade", "head")
    target = create_engine(scratch_url)
    old = old_sqlite_file(tmp_path / "ruilingen.db")
    app_left_running = sqlite3.connect(old)
    app_left_running.execute("pragma journal_mode=wal")
    app_left_running.execute("pragma wal_autocheckpoint=0")  # keep the change in the -wal file
    app_left_running.execute(
        "insert into users (id, name, is_admin, is_active, email_notifications, session_epoch,"
        " created_at, start_page, help_seen) values (9, 'Laatste Voorbeeld', 0, 1, 1, 0,"
        " '2026-12-14 20:00:00', 'aangeboden', 0)"
    )
    app_left_running.commit()
    assert (tmp_path / "ruilingen.db-wal").stat().st_size > 0
    try:
        assert sqlite_move.copy(old, target)["users"] == 3
        assert sqlite_move.verify(old, target) == []
    finally:
        app_left_running.close()
    target.dispose()
