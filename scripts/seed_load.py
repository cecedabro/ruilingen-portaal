"""Test users and shifts for the load test (loadtest/README.md). NEVER for the live app.

    .venv/bin/python -m scripts.seed_load --this-is-a-test-database            # 50 users
    .venv/bin/python -m scripts.seed_load --this-is-a-test-database --check    # after a run
    .venv/bin/python -m scripts.seed_load --this-is-a-test-database --remove   # clean up

Creates N made-up colleagues ("Load 01" … "Load 50", no email), a few open shifts each, and a
set of "rush" shifts that the whole crowd goes for at once. Then it writes one fresh one-time
login token per user to a JSON file (default loadtest/users.json, gitignored; `--out -`
prints it instead). Login tokens are single use: run this again before every load test run.
Running it again first deletes the previous load users with everything of theirs, so every
run starts from the same state.

It refuses to run unless it is told, with --this-is-a-test-database, that this is a test
database, AND the app's settings agree: BASE_URL is localhost, or the copy has an
ENVIRONMENT_LABEL (the test copy's banner) and is not ruilingen.app.

It only imports `app`, so it also runs inside the test pod, which has no scripts/ folder:

    kubectl -n ruilingen-test exec -i deploy/ruilingen-test -- \\
        python - --this-is-a-test-database --out - < scripts/seed_load.py > loadtest/users.json
"""

import argparse
import json
import random
import sys
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy import func, select

from app.config import Settings, get_settings
from app.db import SessionLocal
from app.models import (
    Kind,
    Listing,
    ListingStatus,
    Mode,
    Reaction,
    ReactionStatus,
    User,
    utcnow,
)
from app.services import appdata, logins
from app.services.members import delete_user

KEY = "load_user_ids"  # app_settings: exactly the accounts this script made
PRODUCTION_HOSTS = {"ruilingen.app", "www.ruilingen.app"}
TIMES = [("19:10", "22:30"), ("18:30", "23:00"), ("11:30", "15:00"), ("17:30", "23:45")]
TYPES = ["H", "HG", "GH", "G", "CGH", "CH", "R", "PH"]


def refuse_unless_test(settings: Settings, confirmed: bool) -> None:
    host = (urlparse(settings.base_url).hostname or "").lower()
    local = host in {"localhost", "127.0.0.1", "testserver"} or host.endswith(".localhost")
    if not confirmed:
        raise SystemExit("Refusing: pass --this-is-a-test-database (and never on the live app).")
    if host in PRODUCTION_HOSTS or not (local or settings.environment_label):
        raise SystemExit(
            f"Refusing: BASE_URL is {settings.base_url!r}. Load data only goes into a local "
            "database or a test copy that shows an ENVIRONMENT_LABEL banner."
        )


def load_user_ids(db) -> list[int]:
    return [int(x) for x in (appdata.get_value(db, KEY) or "").split(",") if x]


def remove(db) -> int:
    ids = load_user_ids(db)
    for user in db.scalars(select(User).where(User.id.in_(ids))):
        delete_user(db, user)
    db.commit()
    appdata.set_value(db, KEY, None)  # commits
    return len(ids)


def check(db) -> list[str]:
    """After a run: is the data still consistent? Returns the broken rules (empty = fine)."""
    ids = load_user_ids(db)
    mine = select(Listing.id).where(Listing.user_id.in_(ids))
    stuck = db.scalar(
        select(func.count(Reaction.id))
        .join(Listing, Reaction.listing_id == Listing.id)
        .where(
            Listing.id.in_(mine),
            Listing.status != ListingStatus.OPEN,
            Reaction.status == ReactionStatus.PENDING,
        )
    )
    twice = db.scalar(
        select(func.count()).select_from(
            select(Reaction.listing_id)
            .where(Reaction.listing_id.in_(mine), Reaction.status == ReactionStatus.ACCEPTED)
            .group_by(Reaction.listing_id)
            .having(func.count() > 1)
            .subquery()
        )
    )
    taken_without = db.scalar(
        select(func.count(Listing.id)).where(
            Listing.id.in_(mine),
            Listing.status == ListingStatus.TAKEN,
            ~select(Reaction.id)
            .where(Reaction.listing_id == Listing.id, Reaction.status == ReactionStatus.ACCEPTED)
            .exists(),
        )
    )
    counts = db.execute(
        select(Listing.status, func.count()).where(Listing.id.in_(mine)).group_by(Listing.status)
    ).all()
    reactions = db.execute(
        select(Reaction.status, func.count())
        .where(Reaction.listing_id.in_(mine))
        .group_by(Reaction.status)
    ).all()
    print("listings:", dict(counts), "reactions:", dict(reactions), file=sys.stderr)
    # loadtest/roster_drop.py gives every shift it posts its own note.
    drop = Listing.id.in_(mine), Listing.note.startswith("Roosterdrop ")
    dropped = db.scalar(select(func.count(Listing.id)).where(*drop))
    different = db.scalar(select(func.count(func.distinct(Listing.note))).where(*drop))
    print(f"roster drop: {dropped} shifts saved", file=sys.stderr)
    problems = []
    if dropped != different:
        problems.append(f"{dropped - different} roster drop shifts saved more than once")
    if stuck:
        problems.append(f"{stuck} reactions still pending on a shift that is no longer open")
    if twice:
        problems.append(f"{twice} shifts with more than one accepted reaction")
    if taken_without:
        problems.append(f"{taken_without} taken shifts without an accepted reaction")
    return problems


def seed(db, settings: Settings, users: int, shifts_each: int, rush: int, hours: int) -> dict:
    remove(db)
    rng = random.Random(7)
    today = settings.today()
    now = utcnow()
    names = {n.lower() for n in db.scalars(select(User.name))}
    people = []
    for i in range(1, users + 1):
        name = f"Load {i:02d}"
        if name.lower() in names:
            raise SystemExit(f"Refusing: a user called {name!r} exists and isn't a load user.")
        people.append(User(name=name, created_at=now))
    db.add_all(people)
    db.flush()

    def offer(owner: User, mode: str = Mode.GIVE, **kw) -> Listing:
        start, end = rng.choice(TIMES)
        return Listing(
            kind=Kind.OFFER,
            user_id=owner.id,
            date=today + timedelta(days=rng.randint(2, 20)),
            start=start,
            end=end,
            shift_type=rng.choice(TYPES),
            mode=mode,
            note="",
            created_at=now - timedelta(minutes=rng.randint(1, 600)),
            **kw,
        )

    background = []
    for person in people:
        for k in range(shifts_each):
            if k % 3 == 2:  # every third one is a request ("Nemen")
                background.append(
                    Listing(
                        kind=Kind.WANTED,
                        user_id=person.id,
                        date=today + timedelta(days=rng.randint(2, 20)),
                        wanted_types=",".join(rng.sample(TYPES, 3)),
                        daypart="avond",
                        note="",
                        created_at=now - timedelta(minutes=rng.randint(1, 600)),
                    )
                )
            else:
                background.append(offer(person, rng.choice([Mode.GIVE, Mode.GIVE, Mode.BOTH])))
    # Rush shifts: give-aways owned by the first five users, who also confirm reactions.
    owners = people[: min(5, len(people))]
    rushes = [offer(owners[i % len(owners)]) for i in range(rush)]
    for listing in rushes:
        listing.note = "Snel weg!"
    db.add_all(background + rushes)
    db.commit()
    appdata.set_value(db, KEY, ",".join(str(p.id) for p in people))  # commits

    people_by_id = {p.id: p.name for p in people}
    tokens = []
    for person in people:
        link = logins.make_link(db, settings, person, minutes=hours * 60)  # commits
        tokens.append({"name": person.name, "token": urlparse(link).path.rsplit("/", 1)[-1]})
    return {
        "base_url": settings.base_url,
        "created_at": now.isoformat(timespec="seconds"),
        "valid_hours": hours,
        "users": tokens,
        # In order: the load test goes for one of these per rush window, all users at once.
        "rush": [{"id": lst.id, "owner": people_by_id[lst.user_id]} for lst in rushes],
    }


def main(argv: list[str]) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--this-is-a-test-database", action="store_true", dest="confirmed")
    parser.add_argument("--users", type=int, default=50)
    parser.add_argument("--shifts-each", type=int, default=3, help="open shifts per user")
    parser.add_argument("--rush", type=int, default=30, help="shifts the crowd races for")
    parser.add_argument("--hours", type=int, default=12, help="how long the login tokens work")
    parser.add_argument("--out", default="loadtest/users.json", help="'-' = standard output")
    parser.add_argument("--remove", action="store_true", help="only delete the load users")
    parser.add_argument("--check", action="store_true", help="after a run: is the data sound?")
    args = parser.parse_args(argv)

    settings = get_settings()
    refuse_unless_test(settings, args.confirmed)
    with SessionLocal() as db:
        if args.check:
            problems = check(db)
            print("\n".join(problems) or "consistent", file=sys.stderr)
            raise SystemExit(1 if problems else 0)
        if args.remove:
            print(f"{remove(db)} load users removed", file=sys.stderr)
            return
        data = seed(db, settings, args.users, args.shifts_each, args.rush, args.hours)
    text = json.dumps(data, indent=1)
    if args.out == "-":
        print(text)
    else:
        with open(args.out, "w") as f:
            f.write(text + "\n")
    print(
        f"{len(data['users'])} load users, {len(data['rush'])} rush shifts; "
        f"tokens valid {args.hours} h, single use" + ("" if args.out == "-" else f": {args.out}"),
        file=sys.stderr,
    )


if __name__ == "__main__":
    main(sys.argv[1:])
