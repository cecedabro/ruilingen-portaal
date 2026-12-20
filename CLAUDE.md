# Ruilingen Portaal

Shift-swap board for front-of-house colleagues. FastAPI + Jinja2, Postgres, Dutch UI, code in English.
How it works: docs/architecture.md (code map, request flow, security, concurrency) and
docs/database.md (tables). Deployment: deploy/README.md. Release notes: CHANGELOG.md.
Conventions and merge rules: CONTRIBUTING.md.

## Where things go
- Rules → `app/services/<area>.py` (no HTTP; raise `UserError` with a Dutch message).
- Pages → `app/templates/` + a thin route in `app/web/routes/<area>.py` (POST → redirect).
- Writes that check something before they write go through `services.transaction.run_write`
  (SERIALIZABLE, retried on conflicts); a single unconditional update may commit directly.
- Admin-editable text/lists → `app_settings` via `services/appdata.py`, never hardcoded
  (employer-identifying values must stay out of this public repo).
- Tests → `tests/test_<area>.py`, helpers in `tests/helpers.py`.

## Commands
```bash
docker compose up -d db                              # local Postgres (+ ruilingen_test for the tests)
.venv/bin/pytest -q
.venv/bin/ruff check . && .venv/bin/ruff format .
.venv/bin/alembic revision --autogenerate -m "..."   # after changing app/models.py; read the result
.venv/bin/uvicorn app.main:app --reload             # .env from .env.example; join link: python -m app.cli join-link
```

## Deployment (live at https://ruilingen.app)
- **Branches:** work lands on `dev` (default branch, PRs target it); every push to `dev` builds a
  `dev-<ts>-<sha>` image that Flux deploys to test.ruilingen.app. `main` is what's live.
- **Release-only:** merge `dev` into `main` (release PR, merge commit, never squash), then a
  `vX.Y.Z` tag on `main` → image `X.Y.Z` → Flux image automation in cecedabro/homelab deploys it.
  Pushes to `main` build nothing; CI refuses a tag that isn't on `main`. Keep the `{{version}}`
  tag in CI. Hotfix: PR into `main`, tag, then merge `main` back into `dev`.
- **Dependencies:** pinned in `requirements.lock` (the image installs it); regenerate with
  `uv pip compile pyproject.toml --universal --python-version 3.13 --no-header -o requirements.lock`.
- Live manifests live in cecedabro/homelab (`apps/ruilingen/`); `deploy/homelab/` is a reference
  copy. The image line there carries `# {"$imagepolicy": "flux-system:ruilingen"}`; keep it.
- Every release gets a CHANGELOG entry stating **schema change / new secret keys / manifest
  changes**, even when "none".
  - A schema change means a rollback needs a DB restore: say so.
  - A new required secret key must be added to OpenBao `ruilingen/app` before the release
    (`SESSION_SECRET`, `PLANNING_EMAIL`, `SMTP_USERNAME` and `SMTP_PASSWORD` exist; `DATABASE_URL` is built from `ruilingen/db`
    by the ExternalSecret): tell the owner, or the pod won't start.
  - A manifest change needs updating `deploy/homelab/` and telling the owner to change homelab.

## Must stay true
- 2 replicas, RollingUpdate; one uvicorn worker per pod. The database is a separate Postgres
  16 pod (`ruilingen-db`), reached through `DATABASE_URL`. Anything only one pod may do takes a
  Postgres advisory lock (`app/db.py`): migrations, the cleanup loop. No per-process state that
  must be shared (the rate limiter counts in a table).
- Port 8000. `GET /healthz` returns 200 without auth (probes + status dot).
- Runs as UID 10001 with a read-only root filesystem: only `/tmp` is writable.
  Never write files elsewhere at runtime.
- Behind a Cloudflare tunnel: keep `--proxy-headers --forwarded-allow-ips='*'` in
  docker-entrypoint.sh. `request.client.host` is the real client IP (from X-Forwarded-For);
  use it for any per-IP rate limiting.
- `BASE_URL=https://ruilingen.app`. Production sends mail (`MAIL_BACKEND=smtp`, Resend; SMTP keys
  in OpenBao `ruilingen/app`), but features that need mail must still degrade gracefully when
  `settings.mail_enabled` is false (local, test copy).
- Migrations run at container start and only go forward. A rolling deploy runs the old release
  next to the new one, so every migration must also work for the previous release: add a column
  first (nullable or with a default), stop using it in one release, drop it in a later one.
- The repo is public: no real names, email addresses, schedules or employer branding. Made-up
  example data only (`@voorbeeld.nl`).

## UI
Lean: server-rendered HTML, plain form POST → redirect, no JS framework, system fonts, no
explanations of shift codes (everyone knows them). `app.js` is progressive enhancement only
(tab prefetch + in-place swaps, filters, copy, confirms, theme); every page works without it.
All styling lives in style.css (no inline styles, no hardcoded colours in rules): design
tokens are CSS variables at the top; dark and roze redefine them. Every class must appear in
docs/styleguide.html (tests/test_styleguide.py checks it); update it when you add or change a component.
