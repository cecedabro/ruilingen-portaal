"""Slows down guessing of invite codes and login tokens.

Only *failed* attempts count, per client IP, so a restaurant full of colleagues on one wifi can
all join without tripping it. In memory is enough: there is one process, and a restart just
resets the counters. `request.client.host` is the real IP (see docker-entrypoint.sh).
"""

import time
from collections import defaultdict, deque

from app.services.errors import UserError

MAX_FAILURES = 10
WINDOW_SECONDS = 10 * 60
_MAX_KEYS = 5000  # bounds memory if someone rotates through many addresses

_failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def _recent(key: tuple[str, str], now: float) -> deque[float]:
    hits = _failures[key]
    while hits and now - hits[0] > WINDOW_SECONDS:
        hits.popleft()
    if not hits:
        _failures.pop(key, None)
    return hits


def check(bucket: str, ip: str) -> None:
    """Raise if this address has failed too often in the last few minutes."""
    if len(_recent((bucket, ip), time.monotonic())) >= MAX_FAILURES:
        raise UserError("Te veel pogingen. Probeer het over een paar minuten opnieuw.")


def record_failure(bucket: str, ip: str) -> None:
    now = time.monotonic()
    if len(_failures) >= _MAX_KEYS:
        for key in list(_failures):
            _recent(key, now)
        if len(_failures) >= _MAX_KEYS:
            _failures.clear()  # under attack from many addresses: forget, don't grow
    _failures[(bucket, ip)].append(now)


def reset() -> None:
    _failures.clear()
