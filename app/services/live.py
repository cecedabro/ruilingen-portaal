"""Live boards: what a phone with a board open needs to keep it up to date.

Every open board asks every few seconds whether something changed (app.js, "live boards"). To
keep that cheap with everyone looking at once:

- One snapshot of a board per pod, reused for KEEP_SECONDS, whoever asks. So 60 phones cost one
  board query per 2 seconds, not 60.
- Each card has a `stamp` that changes when the card does (a reaction, another #rank). The phone
  compares stamps and asks only for the cards that are new or different.

A snapshot is always a little old, and the other pod's may be older still. `at` (when the query
started) lets the phone ignore one from before what it already shows; otherwise a shift you just
posted would vanish for a moment.

The bell works the same way but faster: every phone asks once a second, and one query per pod per
BELL_SECONDS answers for everyone.
"""

import threading
import time
import zlib
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models import Kind, Listing, Notification
from app.services import board, shift_types
from app.shifts import ShiftTypes

KEEP_SECONDS = 2.0
BELL_SECONDS = 0.8


@dataclass(frozen=True)
class Snapshot:
    at: int  # epoch milliseconds
    listings: list[Listing]  # loaded with user and reactions; shared between requests: read-only
    places: list[board.Place]  # the same listings in the order of the board
    stamps: dict[str, str]  # per Place.key


_latest: dict[tuple[Kind, bool], Snapshot] = {}
_refreshing = threading.Lock()


def take(db: Session, kind: Kind, now: datetime, *, by_start_time: bool = False) -> Snapshot:
    """The board as it is right now."""
    at = int(time.time() * 1000)  # before the query: everything committed by then is in it
    listings = board.open_listings(db, kind, now)
    types = shift_types.load(db)
    places = board.places(listings, now, by_start_time=by_start_time)
    return Snapshot(at, listings, places, {p.key: _stamp(p.listing, p.rank, types) for p in places})


def recent(db: Session, kind: Kind, now: datetime, *, by_start_time: bool = False) -> Snapshot:
    """The board at most KEEP_SECONDS ago (a bit more while another request refreshes it)."""
    key = (kind, by_start_time)
    snapshot = _latest.get(key)
    if snapshot and time.time() * 1000 - snapshot.at < KEEP_SECONDS * 1000:
        return snapshot
    # One request refreshes; the others make do with the previous snapshot instead of waiting.
    if not _refreshing.acquire(blocking=snapshot is None):
        return snapshot
    try:
        if _latest.get(key) is snapshot:  # nobody did it while we waited
            _latest[key] = take(db, kind, now, by_start_time=by_start_time)
        return _latest[key]
    finally:
        _refreshing.release()


@dataclass(frozen=True)
class Bell:
    """One user's notifications. `stamp` changes when one arrives or is taken back (somebody
    withdrew a reaction), so whenever their "Mijn" may look different."""

    stamp: str = ""
    unread: int = 0
    newest: tuple[int, str, str] | None = None  # latest unread one: id, text, link


@dataclass(frozen=True)
class Bells:
    at: int
    by_user: dict[int, Bell]


_bells: Bells | None = None
_refreshing_bells = threading.Lock()


def bells(db: Session, today: date) -> Bells:
    """Everybody's bell, at most BELL_SECONDS old."""
    global _bells
    old = _bells
    if old and time.time() * 1000 - old.at < BELL_SECONDS * 1000:
        return old
    if not _refreshing_bells.acquire(blocking=old is None):
        return old
    try:
        if _bells is old:
            _bells = _take_bells(db, today)
        return _bells
    finally:
        _refreshing_bells.release()


def _take_bells(db: Session, today: date) -> Bells:
    at = int(time.time() * 1000)
    n = Notification
    # The same rule as the bell on a page (board.nav_counts).
    unread = n.read_at.is_(None) & or_(n.about_date.is_(None), n.about_date >= today)
    newest = {
        row.user_id: (row.id, row.text, row.link)
        for row in db.execute(
            select(n.user_id, n.id, n.text, n.link)
            .where(unread)
            .distinct(n.user_id)
            .order_by(n.user_id, n.id.desc())
        )
    }
    totals = select(n.user_id, func.count(), func.max(n.id), func.count().filter(unread)).group_by(
        n.user_id
    )
    return Bells(
        at,
        {
            user_id: Bell(f"{count}.{last}", fresh, newest.get(user_id))
            for user_id, count, last, fresh in db.execute(totals)
        },
    )


def forget() -> None:
    """Drop the snapshots (tests)."""
    global _bells
    _bells = None
    _latest.clear()


def _stamp(listing: Listing, rank: int, types: ShiftTypes) -> str:
    """Changes whenever the card looks different to someone. A listing itself is never edited,
    except that "alle diensten" follows the list of types on Beheer."""
    reactions = ",".join(str(r.id) for r in listing.pending_reactions)
    wanted = f"{listing.wanted_types}|{listing.want_types}|{types}"
    text = f"{rank}|{reactions}|{listing.user.name}|{wanted}"
    return f"{zlib.crc32(text.encode()):x}"
