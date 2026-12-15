"""Safe writes and the notification outbox.

Concurrency: `run_write` runs every change in a SERIALIZABLE transaction, so a change's checks
("is this shift still open?") and its writes see the same data, as if changes ran one after
the other. When two changes overlap in a way that could break that (a reaction sent while the
owner gives the shift to someone else), Postgres cancels one of them with a serialization
failure, and `run_write` runs it again from scratch on fresh data; it then sees the new state
and the user gets the normal message ("Deze dienst is net aan iemand anders gegeven.").
Plain page loads don't use it: they read in Postgres's default READ COMMITTED and are never
cancelled. tests/test_concurrency.py races a crowd through the real app to prove this. The
conditional UPDATEs in listings.accept stay as a second guard.

Outbox: services call `notify()` while they change data. The in-app notification is part of
the same transaction; the optional email is only queued on the session and sent after the
commit by the web layer (web.responses.send_queued), so a slow mail server never blocks a
click and a rolled-back change never sends mail.
"""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import TypeVar

from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Notification, User

T = TypeVar("T")
_ATTEMPTS = 10
# Postgres's codes for "run it again": serialization failure, deadlock.
_RETRY_CODES = {"40001", "40P01"}


@dataclass
class QueuedMail:
    to: str
    subject: str
    body: str


def run_write(db: Session, fn: Callable[..., T], *args, **kwargs) -> T:
    """Run `fn(db, *args, **kwargs)` in its own SERIALIZABLE transaction and commit it.
    Retries when Postgres cancels it for overlapping with another change; any other exception
    rolls back and propagates."""
    for attempt in range(_ATTEMPTS):
        db.rollback()  # end any read transaction, so we work on the latest data
        db.info["mails"] = []
        try:
            # Must come before the service's first query: it starts the transaction.
            db.connection(execution_options={"isolation_level": "SERIALIZABLE"})
            result = fn(db, *args, **kwargs)
            db.commit()
            return result
        except DBAPIError as e:
            db.rollback()
            if _sqlstate(e) not in _RETRY_CODES or attempt == _ATTEMPTS - 1:
                raise
            # A short random wait, so the changes that collided don't collide again.
            time.sleep(random.uniform(0.005, 0.02) * (attempt + 1))
        except Exception:
            db.rollback()
            raise
    raise AssertionError("unreachable")


def _sqlstate(error: DBAPIError) -> str | None:
    return getattr(error.orig, "sqlstate", None)


def queue_mail(db: Session, mail: QueuedMail) -> None:
    db.info.setdefault("mails", []).append(mail)


def queued_mails(db: Session) -> list[QueuedMail]:
    """Take the mails queued during the last (committed) transaction."""
    return db.info.pop("mails", [])


def notify(
    db: Session,
    user: User,
    text: str,
    link: str = "/mijn",
    *,
    about: date | None = None,
    mail: bool = False,
) -> None:
    """In-app notification (the bell). With `mail=True` also an email, if the user verified
    an address, has mails on, and mail is configured on this server. Only "someone reacted to
    your shift" mails; everything else is bell-only, so mails stay rare and worth reading.
    `about`: the (last) shift day it's about; the notification goes once that day is over."""
    db.add(Notification(user_id=user.id, text=text, link=link, about_date=about))
    settings = get_settings()
    if not (mail and user.email and user.email_notifications and settings.mail_enabled):
        return
    base = settings.base_url
    body = (
        f"Hoi {user.first_name},\n\n{text}\n\n"
        f"Bekijk de reactie en bevestig of wijs af:\n{base}{link}\n\n"
        f"—\n{settings.app_name}. Deze mails uitzetten kan op {base}/account"
    )
    queue_mail(db, QueuedMail(user.email, text, body))
