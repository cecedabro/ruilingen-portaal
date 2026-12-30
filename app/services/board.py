"""What the boards and the tab bar show: open listings, filters, the day picker, counts."""

import contextlib
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models import (
    HiddenDeal,
    Kind,
    Listing,
    ListingStatus,
    Notification,
    Reaction,
    ReactionStatus,
    User,
)
from app.services.listings import Deal
from app.shifts import DAYPART_START, DAYPART_UNTIL, DAYPARTS, ShiftTypes, filter_keys, is_time

MAX_PICKER_WEEKS = 8


def _with_people(stmt):
    """Load the poster and reactions (with their users) in two extra queries, not N."""
    return stmt.options(
        selectinload(Listing.user),
        selectinload(Listing.reactions).selectinload(Reaction.user),
    )


# ---------------------------------------------------------------- listings


def _not_started(listings, now: datetime) -> list[Listing]:
    """A shift leaves the boards as soon as it has begun (local time)."""
    return [lst for lst in listings if lst.info.starts_at > now]


def open_listings(db: Session, kind: Kind, now: datetime) -> list[Listing]:
    """Open listings that haven't started yet, by day and then by who posted first."""
    stmt = select(Listing).where(
        Listing.kind == kind, Listing.status == ListingStatus.OPEN, Listing.date >= now.date()
    )
    items = _not_started(db.scalars(_with_people(stmt)), now)
    items.sort(key=lambda lst: (lst.date, lst.created_at, lst.id))
    return items


@dataclass(frozen=True)
class Place:
    """A listing's place on a board: under one dagdeel of its day, with its number there. A
    request for "hele dag" has a place (and a number) under each dagdeel."""

    listing: Listing
    part: str
    rank: int  # #1, #2, ...: order of posting among the places of this day and dagdeel
    key: str  # "12", and "12-avond" for a second place of the same listing: unique on the page


@dataclass(frozen=True)
class Heading:
    """ "Zaterdag avond", above the places of that dagdeel."""

    day: date
    part: str

    @property
    def key(self) -> str:
        return f"kop-{self.day.isoformat()}-{self.part}"


def places(listings: list[Listing], now: datetime, *, by_start_time: bool = False) -> list[Place]:
    """The board in order: per day, per dagdeel, whoever posted first (colleagues care who was
    first for *their* evening); with `by_start_time` a dagdeel is ordered by shift time instead.
    Computed before filtering, so a filter never changes a number."""
    seen: dict[tuple[date, str], int] = {}
    found = []
    for lst in sorted(listings, key=lambda lst: (lst.created_at, lst.id)):
        parts = lst.info.parts_of_day
        if len(parts) > 1 and lst.date == now.date():  # "hele dag" today: only what's left of it
            parts = [p for p in parts if now.hour < DAYPART_UNTIL[p]]
        for i, part in enumerate(parts):
            seen[lst.date, part] = rank = seen.get((lst.date, part), 0) + 1
            found.append(Place(lst, part, rank, f"{lst.id}-{part}" if i else str(lst.id)))

    def order(place: Place):
        start = place.listing.info.sort_key if by_start_time else ""
        return (place.listing.date, DAYPARTS.index(place.part), start, place.rank)

    return sorted(found, key=order)


def with_headings(items: list[Place]) -> list[Heading | Place]:
    """The places with a heading above each new day + dagdeel."""
    rows: list[Heading | Place] = []
    current = None
    for place in items:
        heading = Heading(place.listing.date, place.part)
        if heading != current:
            rows.append(heading)
            current = heading
        rows.append(place)
    return rows


def my_open_offers(db: Session, user: User, now: datetime) -> list[Listing]:
    """The user's own open offers: shifts they can put forward in a swap proposal."""
    stmt = select(Listing).where(
        Listing.user_id == user.id,
        Listing.kind == Kind.OFFER,
        Listing.status == ListingStatus.OPEN,
        Listing.date >= now.date(),
    )
    items = _not_started(db.scalars(stmt), now)
    items.sort(key=lambda lst: (lst.date, lst.info.sort_key))
    return items


def deal_still_shown(deal: Deal, user: User, now: datetime) -> bool:
    """A completed swap stays in "Mijn" until planning has been mailed, and then until the
    user's preference after the (last) shift has ended: right away, a week, or until
    housekeeping deletes it (None)."""
    if deal.listing.mail_sent_at is None or user.keep_deals_days is None:
        return True
    return now < deal.ends_at + timedelta(days=user.keep_deals_days)


def my_listings(db: Session, user: User, now: datetime) -> list[Listing]:
    """For "Mijn": what the user posted or reacted to that's still relevant. Open ones that
    haven't started, then completed swaps the user is part of (see deal_still_shown) and
    hasn't cleared ("Wissen")."""
    reacted = select(Reaction.listing_id).where(Reaction.user_id == user.id)
    hidden = select(HiddenDeal.listing_id).where(HiddenDeal.user_id == user.id)
    stmt = select(Listing).where(
        or_(Listing.user_id == user.id, Listing.id.in_(reacted)),
        Listing.id.not_in(hidden),
        or_(
            and_(Listing.status == ListingStatus.OPEN, Listing.date >= now.date()),
            Listing.status == ListingStatus.TAKEN,
        ),
    )
    items = []
    for lst in db.scalars(_with_people(stmt)):
        if lst.status == ListingStatus.OPEN:
            if lst.info.starts_at > now:
                items.append(lst)
        elif (deal := Deal.of(lst)) and deal.involves(user) and deal_still_shown(deal, user, now):
            items.append(lst)

    # A swap still waiting for the mail to planning comes first (that's what needs doing), then
    # open shifts, then swaps that were already mailed.
    def rank(lst: Listing) -> int:
        if lst.status != ListingStatus.TAKEN:
            return 1
        return 2 if lst.mail_sent_at else 0

    items.sort(key=lambda lst: (rank(lst), lst.date, lst.info.sort_key))
    return items


# ---------------------------------------------------------------- filters


@dataclass(frozen=True)
class BoardFilter:
    """Board filters as they come from the query string; empty means "no filter". Unknown
    values are dropped, so a hand-edited URL can't break the page."""

    soort: str = ""  # a letter ("H" finds H, HG, PGH, ...) or a word ("Inwerk")
    dagdeel: str = ""
    zaal: str = ""
    vrij: str = ""  # "vrij" = nobody reacted yet, "bezet" = someone did
    dagen: frozenset[date] = frozenset()
    vanaf: str = ""  # "17:00": only shifts that start at or after this time

    @classmethod
    def parse(
        cls, types: ShiftTypes, soort="", dagdeel="", zaal="", vrij="", dagen=(), vanaf=""
    ) -> "BoardFilter":
        days = set()
        for value in list(dagen)[: 7 * MAX_PICKER_WEEKS]:
            with contextlib.suppress(ValueError):
                days.add(date.fromisoformat(value))
        return cls(
            soort=soort if soort in types.filters else "",
            dagdeel=dagdeel if dagdeel in DAYPARTS else "",
            zaal=" ".join(zaal.split())[:60],
            vrij=vrij if vrij in ("vrij", "bezet") else "",
            dagen=frozenset(days),
            vanaf=vanaf if is_time(vanaf) else "",
        )

    @property
    def active(self) -> bool:
        return any((self.soort, self.dagdeel, self.zaal, self.vrij, self.dagen, self.vanaf))

    def matches(self, listing: Listing) -> bool:
        types = [listing.shift_type] if listing.shift_type else listing.wanted_type_list
        taken = bool(listing.pending_reactions)
        return not (
            (self.soort and not any(self.soort in filter_keys(t) for t in types))
            or (self.dagdeel and self.dagdeel not in listing.info.parts_of_day)
            or (self.zaal and (listing.hall or "").lower() != self.zaal.lower())
            or (self.vrij == "vrij" and taken)
            or (self.vrij == "bezet" and not taken)
            or (self.dagen and listing.date not in self.dagen)
            or (self.vanaf and not self.starts_late_enough(listing))
        )

    def starts_late_enough(self, listing: Listing) -> bool:
        """ "Vanaf 17:00": the shift starts at 17:00 or later on its day. A bare dagdeel counts
        from its usual start (avond = 18:00); a request without any time stays visible, since
        it could be any time. An overnight shift counts from its start, not its end."""
        info = listing.info
        if not (info.start or info.daypart):
            return True
        return info.sort_key >= self.vanaf

    def _wants_part(self, place: Place) -> bool:
        """For a "hele dag" request: under which of its dagdelen it's shown."""
        if self.dagdeel:
            return place.part == self.dagdeel
        return not self.vanaf or place.part == "avond" or DAYPART_START[place.part] >= self.vanaf

    def apply(self, items: list[Place]) -> list[Place]:
        return [
            place
            for place in items
            if self.matches(place.listing)
            and (len(place.listing.info.parts_of_day) == 1 or self._wants_part(place))
        ]


# ---------------------------------------------------------------- day picker


def roster_horizon(today: date, release_weekday: int) -> date:
    """Last day of the latest published rooster. Roosters come out on `release_weekday`
    for the week after, so from that day on it's next week's sunday, before it this sunday."""
    sunday = today + timedelta(days=6 - today.weekday())
    return sunday + timedelta(days=7) if today.weekday() >= release_weekday else sunday


@dataclass
class DayChoice:
    day: date
    selectable: bool  # false before today (shown greyed out, to keep weeks aligned)
    count: int  # listings on the board that day
    selected: bool


def day_choices(
    today: date, listings: list[Listing], selected: frozenset[date], release_weekday: int
) -> list[list[DayChoice]]:
    """Whole weeks (monday–sunday) from this week to the end of the latest rooster, or to the
    furthest posted shift if that's later (capped at MAX_PICKER_WEEKS)."""
    last = roster_horizon(today, release_weekday)
    if listings:
        last = max(last, max(lst.date for lst in listings))
    last = min(last, today + timedelta(weeks=MAX_PICKER_WEEKS))
    counts: dict[date, int] = {}
    for lst in listings:
        counts[lst.date] = counts.get(lst.date, 0) + 1

    weeks, monday = [], today - timedelta(days=today.weekday())
    while monday <= last:
        days = (monday + timedelta(days=i) for i in range(7))
        weeks.append([DayChoice(d, d >= today, counts.get(d, 0), d in selected) for d in days])
        monday += timedelta(days=7)
    return weeks


# ---------------------------------------------------------------- tab bar and bell


@dataclass
class NavCounts:
    offers: int  # open "Aangeboden"
    wanted: int  # open "Gezocht"
    todo: int  # reactions waiting for this user's decision ("Mijn" badge)
    unread: int  # unread notifications (bell)


def nav_counts(db: Session, user: User, now: datetime) -> NavCounts:
    stmt = select(Listing).where(Listing.status == ListingStatus.OPEN, Listing.date >= now.date())
    upcoming = _not_started(db.scalars(stmt.options(selectinload(Listing.reactions))), now)
    todo = sum(
        1
        for lst in upcoming
        if lst.user_id == user.id
        for r in lst.reactions
        if r.status == ReactionStatus.PENDING
    )
    unread = db.scalar(
        select(func.count(Notification.id)).where(
            Notification.user_id == user.id,
            Notification.read_at.is_(None),
            or_(Notification.about_date.is_(None), Notification.about_date >= now.date()),
        )
    )
    return NavCounts(
        sum(lst.kind == Kind.OFFER for lst in upcoming),
        sum(lst.kind == Kind.WANTED for lst in upcoming),
        todo,
        unread,
    )
