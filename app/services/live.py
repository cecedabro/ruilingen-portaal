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
"""

import threading
import time
import zlib
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from app.models import Kind, Listing
from app.services import board

KEEP_SECONDS = 2.0


@dataclass(frozen=True)
class Snapshot:
    at: int  # epoch milliseconds
    listings: list[Listing]  # loaded with user and reactions; shared between requests: read-only
    ranks: dict[int, int]
    stamps: dict[int, str]


_latest: dict[tuple[Kind, bool], Snapshot] = {}
_refreshing = threading.Lock()


def take(db: Session, kind: Kind, now: datetime, *, by_start_time: bool = False) -> Snapshot:
    """The board as it is right now."""
    at = int(time.time() * 1000)  # before the query: everything committed by then is in it
    listings = board.open_listings(db, kind, now, by_start_time=by_start_time)
    ranks = board.posting_ranks(listings)
    return Snapshot(at, listings, ranks, {lst.id: _stamp(lst, ranks[lst.id]) for lst in listings})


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


def forget() -> None:
    """Drop the snapshots (tests)."""
    _latest.clear()


def _stamp(listing: Listing, rank: int) -> str:
    """Changes whenever the card looks different to someone. A listing itself is never edited."""
    reactions = ",".join(str(r.id) for r in listing.pending_reactions)
    return f"{zlib.crc32(f'{rank}|{reactions}|{listing.user.name}'.encode()):x}"
