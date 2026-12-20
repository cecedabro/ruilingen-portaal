"""Slows down guessing of invite codes and login tokens.

Only *failed* attempts count, per client IP, so a restaurant full of colleagues on one wifi can
all join without tripping it. The attempts are rows in `login_failures`, so both app pods see
the same count; housekeeping deletes old rows. `request.client.host` is the real IP (see
docker-entrypoint.sh).
"""

from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.models import LoginFailure, utcnow
from app.services.errors import UserError

MAX_FAILURES = 10
WINDOW = timedelta(minutes=10)


def check(db: Session, bucket: str, ip: str, limit: int = MAX_FAILURES) -> None:
    """Raise if this address has failed too often in the last few minutes. Other buckets
    reuse it with their own key and limit (the test mail counts per person, not per IP)."""
    since = utcnow() - WINDOW
    failures = db.scalar(
        select(func.count(LoginFailure.id)).where(
            LoginFailure.bucket == bucket, LoginFailure.ip == ip, LoginFailure.at > since
        )
    )
    if failures >= limit:
        raise UserError("Te veel pogingen. Probeer het over een paar minuten opnieuw.")


def record_failure(db: Session, bucket: str, ip: str) -> None:
    """Count one failed attempt (commits on its own)."""
    db.rollback()
    db.add(LoginFailure(bucket=bucket, ip=ip))
    db.commit()


def forget_old(db: Session) -> None:
    """Housekeeping: attempts outside the window no longer count (the caller commits)."""
    db.execute(delete(LoginFailure).where(LoginFailure.at < utcnow() - WINDOW))
