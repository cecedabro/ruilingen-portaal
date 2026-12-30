"""Members: names, the admin role, and deleting accounts."""

import unicodedata

from sqlalchemy import func, select
from sqlalchemy.orm import Session, defer

from app.models import Listing, ListingStatus, User
from app.services.errors import NameTaken, UserError
from app.services.listings import remove_listing

MAX_NAME = 60


def clean_name(name: str) -> str:
    return " ".join((name or "").split())[:MAX_NAME]


def check_name(db: Session, name: str, exclude_id: int | None = None) -> str:
    """Names are how colleagues recognise each other, so they must be unique."""
    name = clean_name(name)
    if len(name) < 2:
        raise UserError("Vul je naam in.")
    stmt = select(User.id).where(func.lower(User.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    if db.scalar(stmt) is not None:
        raise NameTaken("Die naam is al in gebruik.")
    return name


def rename(db: Session, user: User, name: str) -> None:
    """A new name from Profiel (through `run_write`, like joining: the name check and the rename
    can't be split by someone else taking the name)."""
    user.name = check_name(db, name, exclude_id=user.id)


def _fold(text: str) -> str:
    """For searching: no capitals, no accents ("Zoë" is found with "zoe")."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def search(found: list[tuple[User, bool]], query: str) -> list[tuple[User, bool]]:
    """The members (from `all_members`) with every typed word somewhere in their name."""
    words = _fold(query).split()
    return [row for row in found if all(word in _fold(row[0].name) for word in words)]


def counts(db: Session) -> tuple[int, int]:
    """(members, of whom beheerder)."""
    return db.scalar(select(func.count(User.id))), _admin_count(db)


def all_members(db: Session) -> list[tuple[User, bool]]:
    """For Beheer: every member and whether they have an email address. Admins first, then by
    name. Postgres answers only yes or no: the address is not in the query's result, and reading
    `user.email` on one of these raises an error instead of quietly fetching it."""
    rows = db.execute(
        select(User, User.email.is_not(None))
        .options(defer(User.email, raiseload=True))
        .order_by(User.is_admin.desc(), func.lower(User.name))
    )
    return [(user, has_email) for user, has_email in rows]


def _admin_count(db: Session) -> int:
    return db.scalar(select(func.count(User.id)).where(User.is_admin.is_(True)))


def set_admin(db: Session, target: User, make_admin: bool) -> None:
    """There must always be at least one admin, or nobody could manage the app."""
    if not make_admin and target.is_admin and _admin_count(db) <= 1:
        raise UserError("Dit is de enige beheerder. Maak eerst iemand anders beheerder.")
    target.is_admin = make_admin


def delete_user(db: Session, target: User) -> None:
    """Delete an account and everything of it (listings, reactions, notifications, tokens,
    via ON DELETE CASCADE). Open listings are closed first so whoever reacted is told."""
    if target.is_admin and _admin_count(db) <= 1:
        raise UserError("Dit is de enige beheerder. Maak eerst iemand anders beheerder.")
    for listing in db.scalars(select(Listing).where(Listing.user_id == target.id)):
        if listing.status == ListingStatus.OPEN:
            remove_listing(db, target, listing.id)
    db.flush()
    db.delete(target)


# ---------------------------------------------------------------- preferences (Profiel)

# Form value → stored value; "" stands for None ("until housekeeping deletes it").
KEEP_DEALS = {"0": 0, "7": 7, "": None}
KEEP_READ = {"1": 1, "7": 7, "": None}
START_PAGES = {"aangeboden": "Geven", "gezocht": "Nemen", "mijn": "Mijn"}


def form_value(days: int | None) -> str:
    return "" if days is None else str(days)


def set_preferences(user: User, keep_deals: str, keep_read: str, start_page: str) -> None:
    if keep_deals not in KEEP_DEALS or keep_read not in KEEP_READ or start_page not in START_PAGES:
        raise UserError("Kies een van de opties.")
    user.keep_deals_days = KEEP_DEALS[keep_deals]
    user.keep_read_days = KEEP_READ[keep_read]
    user.start_page = start_page
