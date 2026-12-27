"""One-time links: logging in on another device, and confirming a notification address.

Both are random tokens of which only a SHA-256 hash is stored (a leaked database can't be used
to log in). They're single use and short-lived. Opening one shows a page with a button and
only the POST uses it up: chat apps and mail scanners open links to make previews, and a GET
that logs in would burn the token before the person taps it.
"""

import hashlib
import secrets
from datetime import timedelta
from urllib.parse import quote

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import LoginToken, User, utcnow
from app.services.errors import UserError
from app.services.transaction import QueuedMail, queue_mail

EMAIL_LINK_HOURS = 24


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def make_link(
    db: Session,
    settings: Settings,
    user: User,
    *,
    minutes: int | None = None,
    email: str | None = None,
    next_path: str = "",
) -> str:
    """A one-time URL. With `email` it verifies that address (/email/...), otherwise it logs
    in as `user` (/login/...)."""
    raw = secrets.token_urlsafe(32)
    db.add(
        LoginToken(
            user_id=user.id,
            token_hash=_hash(raw),
            email=email,
            expires_at=utcnow() + timedelta(minutes=minutes or settings.login_link_minutes),
        )
    )
    db.commit()
    link = f"{settings.base_url}/{'email' if email else 'login'}/{raw}"
    if next_path:
        link += f"?next={quote(next_path, safe='/')}"
    return link


def find_token(db: Session, raw: str) -> LoginToken | None:
    """The token if it exists, is unused, not expired, and its user still exists."""
    token = db.scalar(select(LoginToken).where(LoginToken.token_hash == _hash(raw)))
    if token is None or token.used_at is not None or token.expires_at < utcnow():
        return None
    return token if token.user.is_active else None


def consume_login(db: Session, raw: str) -> User | None:
    """Use a login link. Email-verification tokens never log in."""
    token = find_token(db, raw)
    if token is None or token.email or not _use(db, token):
        return None
    db.commit()
    return token.user


def _use(db: Session, token: LoginToken) -> bool:
    """Mark the token used, only if nobody else did in the meantime (two taps on the same link
    from two devices at once): a conditional UPDATE, like listings.accept."""
    used = db.execute(
        update(LoginToken)
        .where(LoginToken.id == token.id, LoginToken.used_at.is_(None))
        .values(used_at=utcnow())
    ).rowcount
    if used != 1:
        db.rollback()
    return used == 1


# ---------------------------------------------------------------- notification email


def normalise_email(email: str) -> str:
    return (email or "").strip().lower()


def mask_email(email: str) -> str:
    """`d•••@v•••.nl`: enough to recognise your own address. Profiel shows it like this because
    an admin can make a login link for a member, and must not learn the address that way."""
    name, _, domain = email.partition("@")
    host, dot, tld = domain.rpartition(".")
    return f"{name[:1]}•••@{host[:1]}•••{dot}{tld}"


def _too_many_links(db: Session, settings: Settings, user: User) -> bool:
    recent = db.scalar(
        select(func.count(LoginToken.id)).where(
            LoginToken.user_id == user.id, LoginToken.created_at > utcnow() - timedelta(hours=1)
        )
    )
    return recent >= settings.login_mails_per_hour


def request_login_mail(db: Session, settings: Settings, email: str) -> None:
    """Queue a login link for the member with this confirmed address. Does nothing for an
    unknown address or after too many links; the page says the same either way, so nobody can
    use it to find out who has an account."""
    email = normalise_email(email)
    user = db.scalar(select(User).where(User.email == email, User.is_active)) if email else None
    if user is None or _too_many_links(db, settings, user):
        return
    link = make_link(db, settings, user)
    queue_mail(
        db,
        QueuedMail(
            email,
            f"Inloggen bij {settings.app_name}",
            f"Hoi {user.first_name},\n\nOpen deze link in de browser die je altijd gebruikt:\n\n"
            f"{link}\n\nHij werkt één keer, {settings.login_link_minutes} minuten lang.\n\n"
            "Niet zelf aangevraagd? Dan kun je deze mail negeren.",
        ),
    )


def request_email_change(db: Session, settings: Settings, user: User, email: str) -> str:
    """Queue a verification mail for a new address. It's only saved once confirmed."""
    email = normalise_email(email)
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 254:
        raise UserError("Dat is geen geldig e-mailadres.")
    if email == user.email:
        raise UserError("Dit e-mailadres staat al ingesteld.")
    if db.scalar(select(User.id).where(User.email == email, User.id != user.id)):
        raise UserError("Dat e-mailadres hoort al bij iemand anders.")
    if _too_many_links(db, settings, user):
        raise UserError("Te veel mails verstuurd. Probeer het over een uur opnieuw.")
    link = make_link(db, settings, user, email=email, minutes=60 * EMAIL_LINK_HOURS)
    queue_mail(
        db,
        QueuedMail(
            email,
            f"Bevestig je e-mailadres voor {settings.app_name}",
            f"Hoi {user.first_name},\n\nKlik om dit adres voor meldingen te gebruiken:\n\n"
            f"{link}\n\nNiet zelf aangevraagd? Dan kun je deze mail negeren.",
        ),
    )
    return link


def pending_email(db: Session, user: User) -> str | None:
    """The address a confirmation mail was sent to and that hasn't been confirmed yet."""
    token = db.scalar(
        select(LoginToken)
        .where(
            LoginToken.user_id == user.id,
            LoginToken.email.is_not(None),
            LoginToken.used_at.is_(None),
            LoginToken.expires_at > utcnow(),
        )
        .order_by(LoginToken.created_at.desc())
    )
    return token.email if token else None


def remove_email(db: Session, user: User) -> None:
    """Forget the address completely: the verified one and any unconfirmed attempt (the
    tokens contain the address, so they go too)."""
    user.email = None
    db.execute(
        delete(LoginToken).where(LoginToken.user_id == user.id, LoginToken.email.is_not(None))
    )
    db.commit()


def verify_email(db: Session, raw: str) -> User | None:
    """Confirm a notification address. Deliberately does not log anyone in."""
    token = find_token(db, raw)
    if token is None or not token.email or not _use(db, token):
        return None
    taken = db.scalar(select(User.id).where(User.email == token.email, User.id != token.user_id))
    if not taken:
        token.user.email = token.email
        # Other unconfirmed attempts (a retry, an older typo) are obsolete now.
        db.execute(
            delete(LoginToken).where(
                LoginToken.user_id == token.user_id,
                LoginToken.email.is_not(None),
                LoginToken.used_at.is_(None),
                LoginToken.id != token.id,
            )
        )
    db.commit()
    return None if taken else token.user
