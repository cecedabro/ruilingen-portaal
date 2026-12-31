"""Your profile ("Profiel"): name, preferences, notification email, devices, deleting it.

Everything redirects to the top of the page, where the message is and the lines show the new
values; only a fresh device link opens its own line."""

from fastapi import APIRouter, BackgroundTasks, Depends, Form, Request
from fastapi.responses import HTMLResponse

from app import mail
from app.config import get_settings
from app.db import get_db
from app.models import User
from app.services import logins, members, ratelimit
from app.services.errors import UserError
from app.services.transaction import run_write
from app.web.responses import ICON_CHOICES, THEMES, flash, redirect, render, send_queued
from app.web.session import log_out, require_user

router = APIRouter()


def _account_page(request: Request, db, user, **ctx):
    return render(
        request,
        "account.html",
        db=db,
        user=user,
        pending_email=logins.pending_email(db, user),
        keep_deals=members.form_value(user.keep_deals_days),
        keep_read=members.form_value(user.keep_read_days),
        start_pages=members.START_PAGES,
        **ctx,
    )


@router.get("/account", response_class=HTMLResponse)
def account(request: Request, user=Depends(require_user), db=Depends(get_db)):
    # The one-time device link made a moment ago (see device_link): shown once.
    return _account_page(request, db, user, device_link=request.session.pop("device_link", None))


@router.post("/account")
def save(
    request: Request,
    name: str = Form(""),
    user=Depends(require_user),
    db=Depends(get_db),
):
    try:
        run_write(db, members.rename, user, name)
    except UserError as e:
        flash(request, str(e), "error")
        return redirect("/account")
    flash(request, "Naam opgeslagen.")
    return redirect("/account")


@router.post("/account/mail")
def switch_mail(
    request: Request,
    on: bool = Form(...),
    user=Depends(require_user),
    db=Depends(get_db),
):
    """Mail about reactions on or off. The form says which, so tapping twice changes nothing."""
    user.email_notifications = on
    db.commit()
    flash(request, f"Mail bij een reactie {'aangezet' if on else 'uitgezet'}.")
    return redirect("/account")


@router.post("/account/voorkeuren")
def save_preferences(
    request: Request,
    keep_deals: str = Form(""),
    keep_read: str = Form(""),
    start_page: str = Form("aangeboden"),
    theme: str = Form(""),
    icon: str = Form(""),
    user=Depends(require_user),
    db=Depends(get_db),
):
    try:
        members.set_preferences(user, keep_deals, keep_read, start_page)
    except UserError as e:
        flash(request, str(e), "error")
        return redirect("/account")
    db.commit()
    flash(request, "Voorkeuren opgeslagen.")
    response = redirect("/account")
    if theme in THEMES:  # per device, like the moon button in the header
        response.set_cookie(
            "theme",
            theme,
            max_age=365 * 86400,
            samesite="lax",
            secure=get_settings().secure_cookies,
        )
    if icon in ICON_CHOICES:  # the app icon, also per device
        response.set_cookie(
            "icon",
            icon,
            max_age=365 * 86400,
            samesite="lax",
            secure=get_settings().secure_cookies,
        )
    return response


@router.post("/account/email")
def set_email(
    request: Request,
    background: BackgroundTasks,
    email: str = Form(""),
    user=Depends(require_user),
    db=Depends(get_db),
):
    """Add or change the address: a confirmation mail is sent first, and the address is only
    saved once its link is opened (so a typo never replaces a working address)."""
    settings = get_settings()
    if not settings.mail_enabled:
        return redirect("/account")
    try:
        link = logins.request_email_change(db, settings, user, email)
    except UserError as e:
        flash(request, str(e), "error")
        return redirect("/account")
    send_queued(db, background)
    flash(request, "Bevestiging verstuurd. Klik op de link in de mail om het adres te bevestigen.")
    if settings.dev_mode:
        flash(request, f"Ontwikkelmodus: {link}")
    return redirect("/account")


TEST_MAILS = 3  # per person per 10 minutes (ratelimit.WINDOW)


@router.post("/account/email/test")
def test_email(request: Request, user=Depends(require_user), db=Depends(get_db)):
    """Send a mail to your own address right now and say whether it went out, so you can
    check that mail arrives (and isn't in spam) before you rely on it."""
    settings = get_settings()
    if not settings.mail_enabled or not user.email:
        return redirect("/account")
    key = f"user:{user.id}"
    try:
        ratelimit.check(db, "testmail", key, limit=TEST_MAILS)
    except UserError:
        flash(
            request,
            "Je hebt net al een paar testmails gestuurd. Probeer het over 10 minuten opnieuw.",
            "error",
        )
        return redirect("/account")
    ratelimit.record_failure(db, "testmail", key)  # every test mail counts, sent or not
    sent = mail.send_checked(
        settings,
        user.email,
        f"Testmail van {settings.app_name}",
        f"Hoi {user.first_name},\n\nDeze mail komt aan. Meldingen over je diensten komen op "
        f"dit adres binnen.\n\n{settings.base_url}/account",
    )
    if sent:
        flash(
            request,
            f"Testmail verstuurd naar {logins.mask_email(user.email)}. "
            "Niets binnen? Kijk ook in je spam.",
        )
    else:
        flash(request, "De testmail kon niet worden verstuurd. Probeer het later opnieuw.", "error")
    return redirect("/account")


@router.post("/account/email/remove")
def remove_email(request: Request, user=Depends(require_user), db=Depends(get_db)):
    """Delete the address from the database (and any unconfirmed attempt)."""
    logins.remove_email(db, user)
    flash(request, "Je e-mailadres is verwijderd.")
    return redirect("/account")


@router.post("/account/device-link")
def device_link(request: Request, user=Depends(require_user), db=Depends(get_db)):
    """A one-time link to open on another device (shown once, on this page)."""
    link = logins.make_link(db, get_settings(), user)
    request.session["device_link"] = link
    return redirect("/account#apparaat")


@router.post("/account/logout-everywhere")
def logout_everywhere(request: Request, user=Depends(require_user), db=Depends(get_db)):
    user.session_epoch += 1  # every existing session cookie is now stale
    db.commit()
    log_out(request)
    flash(request, "Je bent overal uitgelogd.")
    return redirect("/login")


@router.post("/account/delete")
def delete_account(
    request: Request,
    background: BackgroundTasks,
    confirm: str = Form(""),
    user=Depends(require_user),
    db=Depends(get_db),
):
    if confirm.strip().lower() != "verwijder":
        flash(request, 'Typ "verwijder" om je account te verwijderen.', "error")
        return redirect("/account")
    try:
        run_write(db, lambda db: members.delete_user(db, db.get(User, user.id)))
    except UserError as e:
        flash(request, str(e), "error")
        return redirect("/account")
    send_queued(db, background)
    log_out(request)
    flash(request, "Je account en al je gegevens zijn verwijderd.")
    return redirect("/login")
