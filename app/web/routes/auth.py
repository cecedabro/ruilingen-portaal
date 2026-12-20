"""Getting in: invite links (/join), one-time login links (/login/<token>), and confirming a
notification address (/email/<token>). There is no password and no email login."""

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse

from app.db import get_db
from app.services import invites, logins, ratelimit
from app.services.errors import UserError
from app.services.transaction import run_write
from app.web.responses import flash, redirect, render, safe_next
from app.web.session import current_user, log_in, log_out

router = APIRouter()


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str | None = None, user=Depends(current_user)):
    if user:
        return redirect(safe_next(next, "/aangeboden"))
    return render(request, "login.html")


@router.post("/logout")
def logout(request: Request):
    log_out(request)
    return redirect("/login")


def _ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# ---------------------------------------------------------------- invite links


def _join_page(request, db, code: str, name: str = "", error: str = "", status_code=200):
    link = invites.usable_link(db, code)
    return render(request, "join.html", link=link, name=name, error=error, status_code=status_code)


@router.get("/join/{code}", response_class=HTMLResponse)
def join_form(request: Request, code: str, user=Depends(current_user), db=Depends(get_db)):
    if user:
        return redirect("/aangeboden")
    return _join_page(request, db, code)


@router.post("/join/{code}", response_class=HTMLResponse)
def join_submit(request: Request, code: str, name: str = Form(""), db=Depends(get_db)):
    ip = _ip(request)
    try:
        ratelimit.check(db, "join", ip)
        user = run_write(db, invites.join, code, name)
    except UserError as e:
        db.rollback()
        dead = invites.usable_link(db, code) is None
        if dead and not str(e).startswith("Te veel"):  # a wrong code, not a taken name
            ratelimit.record_failure(db, "join", ip)
        # A dead link already says so on the page; only the slow-down needs its own message.
        shown = str(e) if not dead or str(e).startswith("Te veel") else ""
        return _join_page(request, db, code, name, shown, status_code=422)
    log_in(request, user)
    if user.is_admin:
        flash(request, "Welkom! Je bent beheerder: zie Beheer onderaan de pagina.")
    return redirect("/aangeboden")


# ---------------------------------------------------------------- one-time links


@router.get("/login/{token}", response_class=HTMLResponse)
def login_link(request: Request, token: str, next: str | None = None, db=Depends(get_db)):
    """Only shows a button: link previews (chat apps, mail scanners) must not burn the link."""
    found = logins.find_token(db, token)
    if found is not None and found.email:  # an address-verification link, see /email/
        found = None
    return render(
        request,
        "login_confirm.html",
        valid=found is not None,
        name=found.user.first_name if found else "",
        next=safe_next(next, ""),
    )


@router.post("/login/{token}")
def login_link_use(request: Request, token: str, next: str = Form(""), db=Depends(get_db)):
    ip = _ip(request)
    try:
        ratelimit.check(db, "login", ip)
    except UserError as e:
        flash(request, str(e), "error")
        return redirect("/login")
    user = logins.consume_login(db, token)
    if user is None:
        ratelimit.record_failure(db, "login", ip)
        flash(request, "Deze link is verlopen of al gebruikt. Vraag een nieuwe.", "error")
        return redirect("/login")
    log_in(request, user)
    return redirect(safe_next(next, "/aangeboden"))


@router.get("/email/{token}", response_class=HTMLResponse)
def email_link(request: Request, token: str, db=Depends(get_db)):
    found = logins.find_token(db, token)
    valid = found is not None and bool(found.email)
    return render(request, "email_confirm.html", valid=valid, email=found.email if valid else "")


@router.post("/email/{token}", response_class=HTMLResponse)
def email_link_use(request: Request, token: str, db=Depends(get_db)):
    """Confirms the address only; it does not log in on this device."""
    user = logins.verify_email(db, token)
    return render(request, "email_confirm.html", done=user is not None, valid=False, email="")
