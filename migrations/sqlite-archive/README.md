# SQLite migrations (archived)

Ruilingen ran on a SQLite file until the move to Postgres. These are its migrations, from the
first release up to `53d9470c29e7`, the last SQLite schema. Alembic no longer runs them:
`migrations/versions/` starts again with a single Postgres baseline.

They're kept for reference and because `python -m app.cli migrate-from-sqlite` only copies a
SQLite file that is at `53d9470c29e7` (see `app/services/sqlite_move.py`).
