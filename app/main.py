"""The FastAPI application: middleware, error pages, routes and the cleanup loop.

Request flow: SessionMiddleware (signed cookie) → `guard` (CSRF check, security headers) →
a route in app/web/routes → services in app/services → Postgres. See docs/architecture.md.
"""

import asyncio
import contextlib
import logging
import weakref
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.sessions import SessionMiddleware

from app.config import get_settings
from app.db import MAX_CONNECTIONS, SessionLocal
from app.services.housekeeping import cleanup
from app.web.responses import APP_DIR, redirect, render, running_version
from app.web.routes import ROUTERS
from app.web.session import Forbidden, LoginRequired, same_origin

logging.basicConfig(level=logging.INFO, format="%(levelname)s:     %(name)s %(message)s")
log = logging.getLogger("ruilingen")
settings = get_settings()

CLEANUP_EVERY_SECONDS = 6 * 3600
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
    "form-action 'self' mailto:; frame-ancestors 'none'; base-uri 'none'"
)


async def _housekeeping_loop() -> None:
    """Delete old data a few times a day (in every pod; housekeeping.cleanup makes sure only
    one of them does it at a time)."""
    while True:
        try:
            with SessionLocal() as db:
                cleanup(db, settings, settings.today())
        except Exception:
            log.exception("cleanup failed")
        await asyncio.sleep(CLEANUP_EVERY_SECONDS)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    task = asyncio.create_task(_housekeeping_loop())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
app.mount("/assets/{version}", StaticFiles(directory=APP_DIR / "static"), name="assets")
for router in ROUTERS:
    app.include_router(router)


class WaitForAConnection:
    """Handle at most as many requests at once as there are database connections to spare; the
    rest wait their turn here, holding nothing.

    A request takes a connection in one thread and then needs a thread again for its page. With
    more requests than connections, all connections were held by requests waiting for a thread
    while all threads waited for a connection: the app stood still until the 30 s pool timeout.
    /healthz skips the queue, so a busy pod isn't mistaken for a dead one; static files need no
    database."""

    SKIP = ("/healthz", "/static/", "/assets/")

    def __init__(self, app, limit: int):
        self.app = app
        self.limit = limit
        self.queues = weakref.WeakKeyDictionary()  # per event loop: one in the app, more in tests

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"].startswith(self.SKIP):
            return await self.app(scope, receive, send)
        loop = asyncio.get_running_loop()
        queue = self.queues.setdefault(loop, asyncio.Semaphore(self.limit))
        await queue.acquire()
        has_place = True

        def leave():
            nonlocal has_place
            if has_place:
                has_place = False
                queue.release()

        async def send_then_leave(message):
            await send(message)
            # The answer is out. Mail that goes out after it (BackgroundTasks) must not keep a
            # place, or a slow mail server would hold up everybody.
            if message["type"] == "http.response.body" and not message.get("more_body"):
                leave()

        try:
            await self.app(scope, receive, send_then_leave)
        finally:
            leave()


def _asset_version(request: Request) -> str | None:
    """The version a static file is asked for by, or None if it isn't a static file."""
    path = request.url.path
    if path.startswith("/assets/"):
        return path.split("/")[2]
    return request.query_params.get("v", "") if path.startswith("/static/") else None


def _from_another_release(request: Request) -> bool:
    """A page that app.js wants to swap into one that came from another release (still open on
    somebody's phone since before a deploy). That would show new HTML with the old styling."""
    return (
        request.method == "GET"
        and request.headers.get("sec-fetch-dest") == "empty"  # fetch(), not opening a page
        and not request.url.path.startswith(("/live/", "/static/", "/assets/", "/healthz"))
        and request.headers.get("x-app-version") != running_version()
    )


@app.middleware("http")
async def guard(request: Request, call_next):
    """Refuse cross-site POSTs, and add security and caching headers to every response."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and not same_origin(request):
        return PlainTextResponse("Verzoek van een andere site geweigerd.", status_code=403)
    if _from_another_release(request):  # app.js then opens the page the ordinary way
        return PlainTextResponse(
            "Nieuwe versie.", status_code=409, headers={"Cache-Control": "no-store"}
        )
    response = await call_next(request)
    headers = response.headers
    headers.setdefault("Content-Security-Policy", CSP)
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("Referrer-Policy", "same-origin")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    version = _asset_version(request)
    if version and version == running_version() and response.status_code in (200, 304):
        # The URL has the hash of the files, so it can be cached forever. Only by the pod that has
        # those files: during a deploy the other release is asked for them too, and its answer
        # would stay in Cloudflare and on phones for a year.
        headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")
    else:
        headers.setdefault("Cache-Control", "no-store")
    return response


# Middleware added later wraps earlier ones: the session must be there before `guard` runs.
app.add_middleware(
    SessionMiddleware,
    secret_key=settings.session_secret,
    session_cookie="ruilingen_session",
    max_age=settings.session_days * 86400,
    same_site="lax",
    https_only=settings.secure_cookies,
)
app.add_middleware(GZipMiddleware, minimum_size=600)
app.add_middleware(WaitForAConnection, limit=MAX_CONNECTIONS - 3)  # 3 for /healthz


@app.exception_handler(LoginRequired)
async def _login_required(request: Request, _exc):
    target = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return redirect(f"/login?next={target}" if request.method == "GET" else "/login")


@app.exception_handler(Forbidden)
async def _forbidden(request: Request, _exc):
    return PlainTextResponse("Alleen voor beheerders.", status_code=403)


@app.exception_handler(404)
async def _not_found(request: Request, _exc):
    return render(
        request,
        "error.html",
        status_code=404,
        title="Niet gevonden",
        text="Deze pagina bestaat niet (meer).",
    )
