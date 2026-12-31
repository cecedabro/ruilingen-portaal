"""Settings admins change at runtime, stored as key/value rows in `app_settings`.

The zaal/werkplek lists and the planning mail template live in the database rather than in
code: the real room names identify the employer and this repository is public. Until an
admin sets them, generic defaults are used. A werkplek line may end in `| Zaal, Zaal`: it
is then only offered for those zalen.
"""

from sqlalchemy.orm import Session

from app.models import AppSetting
from app.shifts import DAYPARTS, is_time

DEFAULT_LISTS = {
    "halls": ["Grote Zaal", "Kleine Zaal", "Overig"],
    "workplaces": ["Foyer 1", "Foyer 2", "Bar", "Overig"],
}
# Typical shift times per dagdeel: only a starting point that the post form fills in (and
# the poster can change). Admins can set their own on Beheer.
DEFAULT_DAYPART_TIMES = {
    "ochtend": ("09:00", "13:00"),
    "middag": ("13:00", "17:30"),
    "avond": ("18:00", "23:00"),
}
MAX_LIST_ITEMS = 40
MAX_ITEM_LENGTH = 60
MAX_LINE_LENGTH = 160  # a werkplek line may also name its zalen


def get_value(db: Session, key: str) -> str | None:
    row = db.get(AppSetting, key)
    return row.value if row is not None else None


def set_value(db: Session, key: str, value: str | None) -> None:
    """Store a value; `None` removes it (back to the default)."""
    put_value(db, key, value)
    db.commit()


def put_value(db: Session, key: str, value: str | None) -> None:
    """The same without committing, for use inside `run_write`."""
    row = db.get(AppSetting, key)
    if value is None:
        if row is not None:
            db.delete(row)
    elif row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


class Workplace(str):
    """A werkplek name that also knows which zalen it belongs to (empty = any zaal)."""

    halls: tuple[str, ...] = ()

    @classmethod
    def parse(cls, line: str) -> "Workplace":
        """'Bachfoyer | Grote Zaal, Kleine Zaal' -> Workplace('Bachfoyer') with two halls."""
        name, _, rest = line.partition("|")
        item = cls(" ".join(name.split()))
        item.halls = tuple(h for h in (" ".join(p.split()) for p in rest.split(",")) if h)
        return item


def get_list(db: Session, key: str) -> list[str]:
    value = get_value(db, key)
    lines = DEFAULT_LISTS[key] if value is None else [x for x in value.splitlines() if x.strip()]
    if key == "workplaces":
        return [Workplace.parse(line) for line in lines]
    return list(lines)


def set_list(db: Session, key: str, values: list[str]) -> list[str]:
    """Save a list: whitespace tidied, duplicates and empty lines dropped."""
    if key not in DEFAULT_LISTS:
        raise KeyError(key)
    limit = MAX_LINE_LENGTH if key == "workplaces" else MAX_ITEM_LENGTH
    cleaned = (" ".join(v.split())[:limit] for v in values if v.strip())
    unique = list(dict.fromkeys(cleaned))[:MAX_LIST_ITEMS]
    set_value(db, key, "\n".join(unique))
    return unique


def workplaces_by_hall(db: Session) -> tuple[dict[str, list[str]], list[str]]:
    """The werkplekken as Beheer edits them: ({zaal: [names]}, [names for every zaal])."""
    halls = get_list(db, "halls")
    by_hall: dict[str, list[str]] = {h: [] for h in halls}
    everywhere: list[str] = []
    for place in get_list(db, "workplaces"):
        if not place.halls:
            everywhere.append(str(place))
        for hall in halls:
            if hall.lower() in (h.lower() for h in place.halls):
                by_hall[hall].append(str(place))
    return by_hall, everywhere


def _tidy(name: str) -> str:
    """A zaal or werkplek name: whitespace tidied, and without the `|` and `,` that the stored
    werkplek lines use as separators."""
    return " ".join(name.replace("|", " ").replace(",", " ").split())[:MAX_ITEM_LENGTH]


def save_venue(db: Session, halls: list[tuple[str, list[str]]], everywhere: list[str]) -> None:
    """Save zalen and werkplekken from the Beheer editor in one go. `halls` is
    [(zaal, its werkplekken)] in display order. A werkplek travels with its block, so renaming a
    zaal keeps its werkplekken. Empty names are dropped; blocks with the same zaal are merged."""
    merged: dict[str, tuple[str, list[str]]] = {}
    for name, places in halls:
        if hall := _tidy(name):
            merged.setdefault(hall.lower(), (hall, []))[1].extend(places)
    by_hall = dict(list(merged.values())[:MAX_LIST_ITEMS])
    set_list(db, "halls", list(by_hall))
    set_workplaces(db, by_hall, everywhere)


def set_workplaces(db: Session, by_hall: dict[str, list[str]], everywhere: list[str]) -> None:
    """Save the werkplekken from the per-zaal boxes. A name listed under several zalen becomes
    one line 'Bordes | Grote Zaal, Kleine Zaal'; a name in the "alle zalen" box has no zaal."""
    clean = _tidy

    everyone = {clean(n).lower() for n in everywhere if clean(n)}
    restricted: dict[str, tuple[str, list[str]]] = {}  # lowercase name -> (name, its zalen)
    for hall, names in by_hall.items():
        for name in map(clean, names):
            if name and name.lower() not in everyone:
                restricted.setdefault(name.lower(), (name, []))[1].append(hall)
    lines = [f"{name} | {', '.join(halls)}" for name, halls in restricted.values()]
    lines += [clean(n) for n in everywhere]
    set_list(db, "workplaces", lines)


def _parse_daypart_lines(text: str) -> dict[str, tuple[str, str]]:
    """Lines like 'avond 18:00-23:00' -> {'avond': ('18:00', '23:00')}; bad lines are skipped."""
    found = {}
    for line in text.splitlines():
        name, _, span = line.strip().partition(" ")
        start, _, end = (part.strip() for part in span.partition("-"))
        if name in DAYPARTS and is_time(start) and is_time(end):
            found[name] = (start, end)
    return found


def daypart_times(db: Session) -> dict[str, tuple[str, str]]:
    """Typical times per dagdeel: the admin's lines, with the default for any that are missing."""
    return {**DEFAULT_DAYPART_TIMES, **_parse_daypart_lines(get_value(db, "daypart_times") or "")}


def set_daypart_times(db: Session, text: str) -> None:
    """Save the admin's lines (key `daypart_times`); anything that doesn't parse is dropped."""
    parsed = _parse_daypart_lines(text)
    set_value(db, "daypart_times", "\n".join(f"{n} {s}-{e}" for n, (s, e) in parsed.items()))
