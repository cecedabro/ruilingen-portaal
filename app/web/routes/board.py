"""The pages you browse: the two boards, "Mijn" and notifications."""

from dataclasses import replace
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import Kind, Notification, User, utcnow
from app.services import appdata, board, housekeeping, listings, live, planning, shift_types
from app.services.listings import Deal
from app.web.responses import flash, redirect, render, templates
from app.web.session import require_user

router = APIRouter()


def _filter(db: Session, q) -> board.BoardFilter:
    return board.BoardFilter.parse(
        shift_types.load(db),
        q.get("soort", ""),
        q.get("dagdeel", ""),
        q.get("zaal", ""),
        q.get("vrij", ""),
        q.getlist("dag"),
        q.get("vanaf", ""),
    )


def _card_context(db: Session, user: User, snapshot: live.Snapshot, here: str):
    """What the cards need besides the listings (templates/_cards.html)."""
    return dict(
        stamps=snapshot.stamps,
        shift_types=shift_types.load(db),
        halls=appdata.get_list(db, "halls"),
        workplaces=appdata.get_list(db, "workplaces"),
        my_offers=board.my_open_offers(db, user, get_settings().now()),
        here=here,
    )


def _count(items: list[board.Place]) -> int:
    """Shifts, not places: a request for "hele dag" counts once."""
    return len({place.listing.id for place in items})


def _board(request: Request, db: Session, user: User, kind: Kind):
    settings = get_settings()
    now = settings.now()
    flt = _filter(db, request.query_params)
    by_start_time = request.query_params.get("volgorde") == "tijd"
    snapshot = live.take(db, kind, now, by_start_time=by_start_time)
    items = flt.apply(snapshot.places)
    here = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return render(
        request,
        "board.html",
        db=db,
        user=user,
        tab=kind.value,
        kind=kind,
        items=board.with_headings(items),
        shown=_count(items),
        total=len(snapshot.listings),
        live_at=snapshot.at,
        flt=flt,
        by_start_time=by_start_time,
        weeks=board.day_choices(
            now.date(), snapshot.listings, flt.dagen, settings.roster_release_weekday
        ),
        **_card_context(db, user, snapshot, here),
    )


@router.get("/aangeboden", response_class=HTMLResponse)
def offers(request: Request, user=Depends(require_user), db=Depends(get_db)):
    return _board(request, db, user, Kind.OFFER)


@router.get("/gezocht", response_class=HTMLResponse)
def wanted(request: Request, user=Depends(require_user), db=Depends(get_db)):
    return _board(request, db, user, Kind.WANTED)


@router.get("/live/meldingen")
def live_bell(user=Depends(require_user), db=Depends(get_db)):
    """For app.js, once a second on every open page: your bell."""
    bells = live.bells(db, get_settings().today())
    bell = bells.by_user.get(user.id, live.Bell())
    return {"at": bells.at, "stamp": bell.stamp, "unread": bell.unread, "newest": bell.newest}


@router.get("/live/{tab}")
def live_board(request: Request, tab: str, user=Depends(require_user), db=Depends(get_db)):
    """For app.js on an open board with the same filters: which cards are on it now, in order,
    as [key, stamp], headings included. With ?kaarten=1,2,3 the HTML of those cards instead."""
    kind = {"aangeboden": Kind.OFFER, "gezocht": Kind.WANTED}.get(tab)
    if kind is None:
        raise HTTPException(404)
    q = request.query_params
    by_start_time = q.get("volgorde") == "tijd"
    snapshot = live.recent(db, kind, get_settings().now(), by_start_time=by_start_time)
    items = _filter(db, q).apply(snapshot.places)
    rows = board.with_headings(items)
    if "kaarten" not in q:
        cards = [[row.key, snapshot.stamps.get(row.key, "")] for row in rows]
        total = len(snapshot.listings)
        return JSONResponse(
            {"at": snapshot.at, "total": total, "shown": _count(items), "cards": cards}
        )
    wanted = set(q["kaarten"].split(","))
    query = urlencode([(k, v) for k, v in q.multi_items() if k != "kaarten"])
    return templates.TemplateResponse(
        request,
        "_cards.html",
        dict(
            user=user,
            items=[row for row in rows if row.key in wanted],
            **_card_context(db, user, snapshot, f"/{tab}" + (f"?{query}" if query else "")),
        ),
    )


@router.get("/mijn", response_class=HTMLResponse)
def mine(request: Request, user=Depends(require_user), db=Depends(get_db)):
    """Your open listings (with reactions to confirm), your reactions, and completed swaps
    with the ready-made email to planning."""
    settings = get_settings()
    now = settings.now()
    items = []
    for listing in board.my_listings(db, user, now):
        deal = Deal.of(listing)
        mail = planning.compose(db, settings, deal) if deal else None
        items.append((listing, deal, mail))
    undo_id = request.session.get("undo")
    return render(
        request,
        "mine.html",
        db=db,
        user=user,
        tab="mijn",
        items=items,
        shift_types=shift_types.load(db),
        undo=listings.can_undo_remove(db, user, undo_id, now) if undo_id else None,
        my_offers=board.my_open_offers(db, user, now),
    )


@router.get("/meldingen", response_class=HTMLResponse)
def notifications(request: Request, user=Depends(require_user), db=Depends(get_db)):
    """Shows the latest notifications and marks them read (so never prefetch this page)."""
    now = get_settings().now()
    housekeeping.clear_old_notifications(db, user, now)
    items = list(
        db.scalars(
            select(Notification)
            .where(Notification.user_id == user.id)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(100)
        )
    )
    unread_ids = {n.id for n in items if n.read_at is None}
    # Opening this page marks everything read, so the bell shows 0 right away.
    nav = replace(board.nav_counts(db, user, now), unread=0)
    response = render(
        request,
        "notifications.html",
        db=db,
        user=user,
        nav=nav,
        items=items,
        unread_ids=unread_ids,
    )
    if unread_ids:
        db.execute(
            update(Notification)
            .where(Notification.user_id == user.id, Notification.read_at.is_(None))
            .values(read_at=utcnow())
        )
    db.commit()
    return response


@router.post("/meldingen/wissen")
def clear_notifications(request: Request, user=Depends(require_user), db=Depends(get_db)):
    """ "Alles wissen": deletes all of the user's notifications."""
    db.execute(delete(Notification).where(Notification.user_id == user.id))
    db.commit()
    flash(request, "Meldingen gewist.")
    return redirect("/meldingen")


@router.post("/meldingen/{notification_id}/wissen")
def clear_notification(notification_id: int, user=Depends(require_user), db=Depends(get_db)):
    db.execute(
        delete(Notification).where(
            Notification.id == notification_id, Notification.user_id == user.id
        )
    )
    db.commit()
    return redirect("/meldingen")
