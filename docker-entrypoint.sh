#!/bin/sh
set -e
# A new pod is refused by the database for a few seconds (network policy catching up).
python -m app.cli wait-for-db 60
# Bring the database schema up to date before starting. With two pods starting at once, the
# second waits for the first (a Postgres advisory lock in migrations/env.py) and then finds
# nothing left to do. A rolling deploy briefly runs the old release next to the new one, so
# every migration must also work for the previous release (docs/architecture.md).
alembic upgrade head
# One worker per pod; production runs two pods.
# --proxy-headers: trust X-Forwarded-Proto/For from cloudflared (only reachable in-cluster).
# --timeout-keep-alive: longer than cloudflared keeps an idle connection (90 s). The default 5 s
# is just as long as the pause between two live checks, so some hit a connection being closed.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --timeout-keep-alive 100 \
  --proxy-headers --forwarded-allow-ips='*' --no-server-header "$@"
