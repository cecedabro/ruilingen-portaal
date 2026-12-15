from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.models import User
from app.web.responses import (
    BACKGROUND_COLOR,
    DEFAULT_ICON,
    ICON_CHOICES,
    THEME_COLORS,
    app_title,
    next_theme,
    pwa_icon,
    redirect,
    render,
    safe_next,
)
from app.web.session import current_user, require_user

router = APIRouter()


@router.api_route("/healthz", methods=["GET", "HEAD"], include_in_schema=False)
def healthz(db: Session = Depends(get_db)):
    """Used by the Kubernetes probes and the homelab status page: must stay public."""
    db.execute(select(1))
    return PlainTextResponse("ok")


@router.get("/manifest.webmanifest", include_in_schema=False)
def manifest(icon: str = ""):
    """What makes "add to home screen" an app: its own window, name and icon. Public (the
    browser fetches it without cookies) and dynamic, because the test copy has its own name and
    amber icons, so both can sit side by side on a phone. There is deliberately no service
    worker: every release must reach everyone at once (docs/architecture.md, Frontend).
    The chosen icon colour is in the URL (?icon=rood), because there are no cookies here; an
    unknown value means teal."""
    settings = get_settings()
    title = app_title(settings)
    icon = icon if icon in ICON_CHOICES else DEFAULT_ICON
    icons = [
        {"src": pwa_icon(settings, "icon-192", icon), "sizes": "192x192", "type": "image/png"},
        {"src": pwa_icon(settings, "icon-512", icon), "sizes": "512x512", "type": "image/png"},
        {
            "src": pwa_icon(settings, "icon-maskable-512", icon),
            "sizes": "512x512",
            "type": "image/png",
            "purpose": "maskable",
        },
    ]
    return JSONResponse(
        {
            "id": "/",
            "name": title,
            "short_name": title,
            "lang": "nl",
            "start_url": "/",
            "scope": "/",
            "display": "standalone",
            "background_color": BACKGROUND_COLOR,
            "theme_color": THEME_COLORS["light"],
            "icons": icons,
        },
        media_type="application/manifest+json",
    )


@router.get("/")
def home(user: User | None = Depends(current_user)):
    return redirect(f"/{user.start_page}" if user else "/login")


@router.get("/help", response_class=HTMLResponse)
def help_page(request: Request, user: User | None = Depends(current_user), db=Depends(get_db)):
    """How the app works. Public, so the join page can link to it. Reading it also hides the
    "Nieuw hier?" banner."""
    if user is not None and not user.help_seen:
        user.help_seen = True
        db.commit()
    return render(request, "help.html", db=db, user=user)


@router.post("/help/gezien")
def help_seen(next: str = Form(""), user=Depends(require_user), db=Depends(get_db)):
    """Closes the "Nieuw hier?" banner for good."""
    user.help_seen = True
    db.commit()
    return redirect(safe_next(next, "/"))


@router.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request, user: User | None = Depends(current_user), db=Depends(get_db)):
    return render(request, "privacy.html", db=db, user=user)


@router.post("/theme")
def toggle_theme(request: Request, next: str = Form("")):
    """Light/dark switch, remembered per device in a cookie. app.js flips it instantly
    without this round-trip; this is the fallback without JavaScript."""
    response = redirect(safe_next(next, "/"))
    response.set_cookie(
        "theme",
        next_theme(request),
        max_age=365 * 86400,
        samesite="lax",
        secure=get_settings().secure_cookies,
    )
    return response
