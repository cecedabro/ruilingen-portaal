"""Admin commands for the server shell, e.g. to get the first admin in without any mail:

    kubectl -n ruilingen exec deploy/ruilingen -- python -m app.cli admin-link "Your Name"
    kubectl -n ruilingen exec deploy/ruilingen -- python -m app.cli join-link
    kubectl -n ruilingen exec deploy/ruilingen -- python -m app.cli set-list halls "A;B;Overig"
    kubectl -n ruilingen exec deploy/ruilingen -- python -m app.cli demo-seed     (or demo-remove)
    python -m app.cli migrate-from-sqlite /old/ruilingen.db      (once; see deploy/README.md)
    python -m app.cli migrate-from-sqlite /old/ruilingen.db --verify
    python -m app.cli wait-for-db [seconds]       (entrypoint: until Postgres accepts us)

`admin-link` creates the user if needed, makes them admin and prints a one-time login link
(valid 60 minutes). Open it on your phone; you stay logged in there.
`migrate-from-sqlite` copies the old SQLite file into the (empty) Postgres database and checks
every table, row by row and value by value; `--verify` only checks. Backups: docs/runbook.md.
"""

import sys
import time
from pathlib import Path

from sqlalchemy import func, select, text
from sqlalchemy.exc import OperationalError

from app.config import get_settings
from app.db import SessionLocal, engine
from app.models import User
from app.services import appdata, demo, invites, logins, members, sqlite_move


def main(argv: list[str]) -> int:
    settings = get_settings()
    if argv[:1] == ["wait-for-db"] and len(argv) in (1, 2):
        return wait_for_db(float(argv[1]) if len(argv) == 2 else 60)
    if argv[:1] == ["migrate-from-sqlite"] and len(argv) in (2, 3):
        return _migrate_from_sqlite(Path(argv[1]), only_verify=argv[2:] == ["--verify"])
    with SessionLocal() as db:
        if argv[:1] == ["demo-seed"]:
            print(f"{demo.seed(db, settings.today())} demo-collega's aangemaakt")
            return 0
        if argv[:1] == ["demo-remove"]:
            print(f"{demo.remove(db)} demo-collega's verwijderd")
            return 0
        if argv[:1] == ["join-link"]:
            print(invites.url(settings, invites.main_link(db)))
            return 0
        if argv[:1] == ["set-list"] and len(argv) == 3 and argv[1] in appdata.DEFAULT_LISTS:
            print("\n".join(appdata.set_list(db, argv[1], argv[2].split(";"))))
            return 0
        if argv[:1] == ["admin-link"] and len(argv) == 2:
            name = members.clean_name(argv[1])
            user = db.scalar(select(User).where(func.lower(User.name) == name.lower()))
            if user is None:
                user = User(name=name)
                db.add(user)
            user.is_admin = True
            user.is_active = True
            db.commit()
            print(logins.make_link(db, settings, user, minutes=60))
            return 0
    print(__doc__)
    return 2


def wait_for_db(seconds: float, *, interval: float = 2.0) -> int:
    """Wait until Postgres accepts a connection. A brand-new pod is refused for a few seconds
    while the cluster's network policy catches up, and the database may still be starting."""
    deadline = time.monotonic() + seconds
    while True:
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            return 0
        except OperationalError as e:
            if time.monotonic() >= deadline:
                print(f"database niet bereikbaar: {e.orig}", file=sys.stderr)
                return 1
            print("wachten op de database...", file=sys.stderr)
            time.sleep(interval)


def _migrate_from_sqlite(db_file: Path, only_verify: bool) -> int:
    try:
        if not only_verify:
            for table, count in sqlite_move.copy(db_file, engine).items():
                print(f"{table}: {count}")
        problems = sqlite_move.verify(db_file, engine)
    except sqlite_move.MoveError as e:
        print(f"niet verhuisd: {e}", file=sys.stderr)
        return 1
    for problem in problems:
        print(f"VERSCHIL {problem}", file=sys.stderr)
    print("klopt: elke tabel en elke waarde is gelijk" if not problems else "klopt NIET")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
