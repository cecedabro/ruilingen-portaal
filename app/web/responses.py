"""Rendering pages and the POST → redirect → GET pattern."""

import hashlib
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fastapi import BackgroundTasks, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app import mail
from app.config import get_settings
from app.models import User
from app.services import board, logins
from app.services.errors import UserError
from app.services.transaction import queued_mails, run_write
from app.shifts import (
    DAYPARTS,
    DAYS,
    DAYS_LONG,
    MONTHS,
    fmt_date,
    fmt_date_long,
    fmt_stamp,
)

APP_DIR = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=APP_DIR / "templates")
templates.env.filters["mask_email"] = logins.mask_email


def static_version() -> str:
    """Hash of all static files. Asset URLs carry it (/assets/<hash>/style.css, or ?v=<hash>), so
    they can be cached forever and a deploy still reaches every browser immediately."""
    digest = hashlib.sha256()
    for path in sorted((APP_DIR / "static").rglob("*")):
        if path.is_file():
            digest.update(path.read_bytes())
    return digest.hexdigest()[:10]


def running_version() -> str:
    """The version this pod serves (in development: of the files as they are now)."""
    return static_version() if get_settings().dev_mode else templates.env.globals["static_v"]


def _stamp(dt: datetime) -> str:
    tz = get_settings().tz
    return fmt_stamp(dt.astimezone(tz), datetime.now(tz))


def _today_iso() -> str:
    """Today in the venue's timezone, for date inputs' `min` (macros can't see page variables)."""
    return get_settings().today().isoformat()


templates.env.globals.update(
    DAYS_LONG=DAYS_LONG,
    DAYPARTS=DAYPARTS,
    fmt_date=fmt_date,
    fmt_date_long=fmt_date_long,
    stamp=_stamp,
    today_iso=_today_iso,
    now_ms=lambda: int(time.time() * 1000),
    DAYS=DAYS,
    MONTHS=MONTHS,
    static_v=static_version(),
)


THEMES = ("light", "dark", "roze")

# The header colour (--nav) of each theme, for the browser's address bar (<meta theme-color>).
# tests/test_pwa.py checks these against the tokens in style.css.
THEME_COLORS = {"light": "#1f2a37", "dark": "#0a0e13", "roze": "#f9e1ea"}
BACKGROUND_COLOR = "#f4f5f7"  # light --bg, the splash screen of the installed app


def app_title(settings) -> str:
    """The name under the home-screen icon. The test copy says so, so both can sit side by side."""
    return f"{settings.app_name} test" if settings.environment_label else settings.app_name


# The app icon each colleague can pick in Profiel (colour names; teal is the default). Which
# icon is per device, in the `icon` cookie. The test copy ignores it and is always amber.
ICON_CHOICES = {"teal": "Teal", "rood": "Rood", "roze": "Roze"}
DEFAULT_ICON = "teal"


def icon_of(request: Request) -> str:
    """The device's chosen app icon from its cookie (teal unless it names a known one)."""
    icon = request.cookies.get("icon", "")
    return icon if icon in ICON_CHOICES else DEFAULT_ICON


def _variant(settings, icon: str) -> str:
    if settings.environment_label:
        return "test"
    return icon if icon in ICON_CHOICES else DEFAULT_ICON


def _file_prefix(variant: str) -> str:
    return "" if variant == DEFAULT_ICON else f"{variant}-"


def static_url(file: str) -> str:
    """URL of a static file, with the version so it can be cached."""
    return f"/static/{file}?v={templates.env.globals['static_v']}"


def pwa_icon(settings, name: str, icon: str = DEFAULT_ICON) -> str:
    """URL of a home-screen icon (icon-192, icon-512, icon-maskable-512, apple-touch-icon) in
    the chosen colour; the test copy always has its own amber set."""
    prefix = _file_prefix(_variant(settings, icon))
    return static_url(f"icons/{prefix}{name}.png")


def icon_svg(variant: str) -> str:
    """URL of the SVG of one colour (the picture next to its radio button in Profiel)."""
    file = "icon.svg" if variant == DEFAULT_ICON else f"icon-{variant}.svg"
    return static_url(file)


def favicon(settings, icon: str = DEFAULT_ICON) -> str:
    """URL of the SVG favicon in the chosen colour (amber on the test copy)."""
    return icon_svg(_variant(settings, icon))


def manifest_url(settings, icon: str = DEFAULT_ICON) -> str:
    """Browsers fetch the manifest without cookies, so the choice is in the URL."""
    if settings.environment_label or icon not in ICON_CHOICES or icon == DEFAULT_ICON:
        return "/manifest.webmanifest"
    return f"/manifest.webmanifest?icon={icon}"


templates.env.globals.update(
    app_title=app_title,
    pwa_icon=pwa_icon,
    favicon=favicon,
    icon_svg=icon_svg,
    static_url=static_url,
    manifest_url=manifest_url,
    ICON_CHOICES=ICON_CHOICES,
    THEME_COLORS=THEME_COLORS,
)


def theme_of(request: Request) -> str:
    """The device's theme from its cookie (light unless it names a known one)."""
    theme = request.cookies.get("theme", "")
    return theme if theme in THEMES else "light"


def next_theme(request: Request) -> str:
    """The header button cycles light -> dark -> roze -> light."""
    return {"light": "dark", "dark": "roze", "roze": "light"}[theme_of(request)]


def flash(request: Request, text: str, kind: str = "ok") -> None:
    """A one-time message shown on the next page ("ok" or "error")."""
    request.session["flash"] = [*request.session.get("flash", []), [kind, text]]


def render(
    request: Request,
    template: str,
    *,
    db: Session | None = None,
    user: User | None = None,
    status_code: int = 200,
    **ctx,
) -> Response:
    """Render a page. With `db` and `user`, the tab-bar counts and bell are filled in too."""
    settings = get_settings()
    if settings.dev_mode:  # pick up CSS/JS edits without a restart
        ctx["static_v"] = static_version()
    ctx.update(
        request=request,
        user=user,
        settings=settings,
        theme=theme_of(request),
        icon=icon_of(request),
        # A background prefetch (see app.js) must not use up messages meant for a real page.
        messages=[] if request.headers.get("x-prefetch") else request.session.pop("flash", []),
    )
    if user is not None and db is not None:
        ctx.setdefault("nav", board.nav_counts(db, user, settings.now()))
    return templates.TemplateResponse(request, template, ctx, status_code=status_code)


def safe_next(target: str | None, default: str) -> str:
    """Only allow redirects to our own paths (no //evil.com, no absolute URLs)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default


def redirect(target: str) -> RedirectResponse:
    return RedirectResponse(target, status_code=303)


def send_queued(db: Session, background: BackgroundTasks) -> None:
    """Send mails queued by the last committed transaction, after the response is out."""
    settings = get_settings()
    for m in queued_mails(db):
        background.add_task(mail.send, settings, m.to, m.subject, m.body)


def run_action(
    request: Request,
    db: Session,
    background: BackgroundTasks,
    fn: Callable,
    *args,
    ok: str | None,
    go_to: str,
    **kwargs,
) -> Response:
    """The standard POST handler body: run one state change through `run_write`, flash the
    outcome (or the rule that was broken), send queued mails, and redirect to `go_to`."""
    try:
        run_write(db, fn, *args, **kwargs)
    except UserError as e:
        flash(request, str(e), "error")
    else:
        send_queued(db, background)
        if ok:
            flash(request, ok)
    return redirect(go_to)
