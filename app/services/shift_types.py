"""The types of shift colleagues choose from ("soort"), editable on Beheer.

Two groups: the ordinary ones, which "alle diensten" stands for, and the special ones that not
everybody can work, which are always mentioned separately. Stored in `app_settings` as one type
per line, the special ones as `R | apart`.
"""

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models import Listing, ListingStatus
from app.services import appdata
from app.services.errors import UserError
from app.shifts import ALL_ORDINARY, DEFAULT_TYPES, ShiftTypes

KEY = "shift_types"
SPECIAL = "apart"
MAX_LENGTH = 8  # listings.shift_type
MAX_TOGETHER = 80  # listings.wanted_types: all of them, with commas


def load(db: Session) -> ShiftTypes:
    value = appdata.get_value(db, KEY)
    if not value:
        return DEFAULT_TYPES
    ordinary, special = [], []
    for line in value.splitlines():
        name, _, group = (part.strip() for part in line.partition("|"))
        (special if group == SPECIAL else ordinary).append(name)
    return ShiftTypes(tuple(ordinary), tuple(special))


def _tidy(names: list[str]) -> tuple[str, ...]:
    """Whitespace, separators, empty ones and doubles out."""
    kept: dict[str, str] = {}
    for name in names:
        if clean := " ".join(name.replace("|", " ").replace(",", " ").split()):
            kept.setdefault(clean.casefold(), clean)
    return tuple(kept.values())


def check(ordinary: list[str], special: list[str]) -> ShiftTypes:
    types = ShiftTypes(_tidy(ordinary), _tidy(special))
    if not types.ordinary:
        raise UserError("Er moet minstens één gewone soort overblijven.")
    for name in types.all:
        if len(name) > MAX_LENGTH:
            raise UserError(f'"{name}" is te lang: hoogstens {MAX_LENGTH} tekens.')
        if name.casefold() == ALL_ORDINARY:
            raise UserError(f'"{name}" kan niet: dat betekent al "alle diensten".')
    both = {n.casefold() for n in types.ordinary} & {n.casefold() for n in types.special}
    for name in types.special:
        if name.casefold() in both:
            raise UserError(f"{name} staat in allebei de groepen. Haal hem uit een van de twee.")
    if len(",".join(types.all)) > MAX_TOGETHER:
        raise UserError("Dit zijn te veel soorten bij elkaar. Haal er een paar weg.")
    return types


def save(db: Session, ordinary: list[str], special: list[str]) -> None:
    """Save the list (through `run_write`). Shifts already posted keep the type they have. Only
    open posts for "alle diensten" follow the change: they still mean all of them."""
    old, new = load(db), check(ordinary, special)
    lines = [*new.ordinary, *(f"{name} | {SPECIAL}" for name in new.special)]
    appdata.put_value(db, KEY, "\n".join(lines))

    def follow(stored: str | None) -> str | None:
        codes = (stored or "").split(",")
        if not set(old.ordinary) <= set(codes):
            return stored
        return ",".join(new.chosen([ALL_ORDINARY, *codes]))

    open_posts = select(Listing).where(
        Listing.status == ListingStatus.OPEN,
        or_(Listing.wanted_types.is_not(None), Listing.want_types.is_not(None)),
    )
    for listing in db.scalars(open_posts):
        listing.wanted_types = follow(listing.wanted_types)
        listing.want_types = follow(listing.want_types)
