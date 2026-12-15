"""Many colleagues clicking at the same moment, through the real app (HTTP, sessions, CSRF
guard, run_write). Every request must end in a normal redirect, never a 500; the database
must end up consistent; and whoever loses a race gets a clear Dutch message.

Each simulated person has their own TestClient (their own phone). A barrier releases all
threads at once, so the requests really overlap in the single SQLite file.
"""

import re
import threading
from collections import Counter
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.db import SessionLocal
from app.main import app
from app.models import Listing, ListingStatus, ReactionStatus
from tests.conftest import login, make_user
from tests.helpers import TODAY, notifications_for, post_offer, reactions

CROWD = 20
FLASH = re.compile(r'<div class="flash (?P<kind>\w+)"[^>]*>(?P<text>[^<]*)</div>')

# Everything a loser of a race may be told (services/listings.py). Anything else is a bug.
TAKEN = "Deze dienst is net aan iemand anders gegeven."
RACE_MESSAGES = {
    "Je hebt hier al op gereageerd.",
    TAKEN,
    "Deze reactie is al ingetrokken of afgehandeld.",
    "Deze reactie is net ingetrokken.",
}


def crowd(n: int, prefix: str = "Load"):
    """n logged-in colleagues with made-up names, each with their own browser."""
    out = []
    for i in range(1, n + 1):
        user = make_user(f"{prefix} {i:02d}")
        out.append((user, login(TestClient(app), user)))
    return out


def at_once(calls):
    """Run the callables in parallel threads, released together. Returns their results in
    order; an exception in a thread (e.g. a 500 from TestClient) is returned, not lost."""
    barrier = threading.Barrier(len(calls))
    results: list = [None] * len(calls)

    def run(i, call):
        barrier.wait()
        try:
            results[i] = call()
        except Exception as e:  # noqa: BLE001 - reported by the assertions below
            results[i] = e

    threads = [threading.Thread(target=run, args=(i, c)) for i, c in enumerate(calls)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


def flash_of(page: str) -> tuple[str, str]:
    """(kind, text) of the first flash message on a page."""
    found = FLASH.search(page)
    assert found, page[:500]
    return found["kind"], found["text"]


def post(client, path, **data):
    """A POST as a phone does it: 303 to a page that shows the outcome."""
    r = client.post(path, data=data, follow_redirects=False)
    assert r.status_code == 303, (path, r.status_code, r.text[:300])
    return flash_of(client.get(r.headers["location"]).text)


def test_crowd_reacts_to_one_shift_at_once():
    (owner, o_client), *others = crowd(CROWD + 1)
    listing = post_offer(o_client)

    results = at_once([lambda c=c: post(c, f"/listings/{listing.id}/react") for _, c in others])

    assert results == [("ok", "Gereageerd.")] * CROWD
    rows = reactions(listing.id)
    assert len(rows) == CROWD
    assert len({r.user_id for r in rows}) == CROWD
    assert {r.status for r in rows} == {ReactionStatus.PENDING}
    # Order is unambiguous: (created_at, id) gives every reaction its own place.
    assert len({(r.created_at, r.id) for r in rows}) == CROWD
    assert sum("overnemen" in t for t in notifications_for(owner)) == CROWD


def test_double_tap_from_many_tabs_makes_one_reaction():
    owner = make_user("Load Eigenaar")
    o_client = login(TestClient(app), owner)
    listing = post_offer(o_client)
    taker = make_user("Load Nemer")
    tabs = [login(TestClient(app), taker) for _ in range(10)]

    results = at_once([lambda c=c: post(c, f"/listings/{listing.id}/react") for c in tabs])

    assert Counter(results) == {
        ("ok", "Gereageerd."): 1,
        ("error", "Je hebt hier al op gereageerd."): 9,
    }
    assert len(reactions(listing.id)) == 1


def test_owner_confirming_many_reactions_at_once_gives_the_shift_away_once():
    (owner, _), *others = crowd(CROWD + 1)
    o_client = login(TestClient(app), owner)
    listing = post_offer(o_client)
    for _, c in others:
        assert post(c, f"/listings/{listing.id}/react") == ("ok", "Gereageerd.")
    # The owner taps "Bevestigen" on every reaction at once, from as many tabs.
    tabs = [login(TestClient(app), owner) for _ in range(CROWD)]
    ids = [r.id for r in reactions(listing.id)]

    results = at_once(
        [
            lambda c=c, rid=rid: post(c, f"/reactions/{rid}/accept")
            for c, rid in zip(tabs, ids, strict=False)
        ]
    )

    assert not [r for r in results if isinstance(r, Exception)], results
    assert results.count(("ok", "Rond! Mail nu planning.")) == 1, results
    assert {text for kind, text in results if kind == "error"} <= RACE_MESSAGES
    statuses = Counter(r.status for r in reactions(listing.id))
    assert statuses == {ReactionStatus.ACCEPTED: 1, ReactionStatus.EXPIRED: CROWD - 1}
    with SessionLocal() as s:
        assert s.get(Listing, listing.id).status == ListingStatus.TAKEN


@pytest.mark.xfail(
    reason="Known race: run_write reads before SQLite's write lock is taken, so a reaction can "
    "land as 'pending' on a shift that was given away a moment earlier. Fix: BEGIN IMMEDIATE "
    "in run_write (separate PR); then remove this marker.",
    strict=False,
)
def test_crowd_takes_shifts_while_the_owner_confirms():
    """Reacting and confirming overlap: nobody is left waiting on a shift that's gone."""
    (owner, o_client), *others = crowd(CROWD + 1)
    listing = post_offer(o_client)
    first_user, first_client = others[0]
    assert post(first_client, f"/listings/{listing.id}/react") == ("ok", "Gereageerd.")
    first = reactions(listing.id)[0]

    calls = [lambda: post(o_client, f"/reactions/{first.id}/accept")]
    calls += [lambda c=c: post(c, f"/listings/{listing.id}/react") for _, c in others[1:]]
    results = at_once(calls)

    assert not [r for r in results if isinstance(r, Exception)], results
    assert results[0] == ("ok", "Rond! Mail nu planning.")
    for kind, text in results[1:]:
        assert (kind, text) in {("ok", "Gereageerd."), ("error", TAKEN)}
    rows = reactions(listing.id)
    assert [r.user_id for r in rows if r.status == ReactionStatus.ACCEPTED] == [first_user.id]
    # The invariant that matters: a taken shift has no reactions still waiting.
    assert not [r for r in rows if r.status == ReactionStatus.PENDING]


def test_crowd_posts_at_once_and_every_shift_lands():
    people = crowd(CROWD)
    per_person = 3

    def post_three(c, i):
        out = []
        for k in range(per_person):
            day = TODAY + timedelta(days=1 + (i + k) % 5)
            r = c.post(
                "/plaatsen",
                data={
                    "kind": "offer",
                    "day": day.isoformat(),
                    "start": "18:00",
                    "end": "23:00",
                    "code": "HG",
                    "note": f"load {i}-{k}",
                },
                follow_redirects=False,
            )
            out.append(r.status_code)
        return out

    results = at_once([lambda c=c, i=i: post_three(c, i) for i, (_, c) in enumerate(people)])

    assert results == [[303] * per_person] * CROWD, results
    with SessionLocal() as s:
        total = s.scalar(select(func.count(Listing.id)))
        notes = set(s.scalars(select(Listing.note)))
        per_user = Counter(s.scalars(select(Listing.user_id)))
    assert total == CROWD * per_person
    assert notes == {f"load {i}-{k}" for i in range(CROWD) for k in range(per_person)}
    assert set(per_user.values()) == {per_person}
