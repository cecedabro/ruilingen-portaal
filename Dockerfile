FROM python:3.13.16-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
# DATABASE_URL (Postgres) must be set when the container runs: see docker-compose.yml, or the
# Deployment in deploy/homelab/.

WORKDIR /srv
# Dependencies first, so code changes don't reinstall them. requirements.lock pins every library
# (also the indirect ones), so the image that goes live has exactly the versions test had.
COPY requirements.lock ./
RUN pip install -r requirements.lock

COPY app ./app
COPY migrations ./migrations
COPY alembic.ini docker-entrypoint.sh ./
# The app writes nothing to disk (all data is in Postgres), so the root filesystem can be
# read-only; only /tmp must be writable.
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app

USER 10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
ENTRYPOINT ["./docker-entrypoint.sh"]
