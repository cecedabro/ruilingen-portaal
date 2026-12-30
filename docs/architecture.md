# Architecture

How Ruilingen works, from a tap on the phone to a row in the database. For the tables
themselves see [database.md](database.md); for running it in the cluster see
[../deploy/README.md](../deploy/README.md).

## The short version

Two identical app pods (FastAPI + uvicorn, one process each) render HTML pages on the server
(Jinja2 templates) and store everything in one Postgres database. There is no separate frontend app, no JavaScript
framework and no API: the browser gets plain HTML, plain forms POST back, and a small
`app.js` makes navigation feel instant.

```mermaid
flowchart TD
    P([phone]) -->|HTTPS| CF[Cloudflare]
    CF -->|tunnel| CD[cloudflared]
    CD -->|HTTP| U["uvicorn: 2 pods, 1 process each<br/>app/main.py"]
    U --> M["Middleware<br/>SessionMiddleware: signed cookie, who you are<br/>guard: CSRF check, security + cache headers<br/>GZip"]
    M --> R["app/web/routes/*<br/>thin: read the form, call a service, render or redirect"]
    R --> S["app/services/*<br/>all business rules (no HTTP), raise UserError"]
    S --> D["app/models.py<br/>SQLAlchemy tables"]
    D --> DB[("Postgres 16<br/>ruilingen-db pod, Longhorn volume")]
```

## Code map

```
app/
  main.py            builds the app: middleware, error pages, routers, cleanup loop
  config.py          Settings from environment variables (+ .env locally)
  db.py              Postgres engine, Session per request, advisory lock ids
  models.py          the tables (docs/database.md)
  shifts.py          pure domain helpers: shift types, ShiftInfo, Dutch dates
  mail.py            optional SMTP sending (notifications only)
  cli.py             server-shell commands: admin-link, join-link, set-list, migrate-from-sqlite
  services/          business rules, one module per area
    live.py            what changed on an open board: shared snapshot, a stamp per card
    board.py           what the boards show: ordering, posting rank, filters (incl. "vanaf" time), day picker
    listings.py        post / react / confirm / withdraw / remove (+ undo); Deal (a completed swap)
    invites.py         invite links: the group-chat link, extra links, admin links
    logins.py          one-time login links, email verification
    ratelimit.py       slows down guessing of invite codes and login tokens (login_failures)
    members.py         names, admin role, deleting members
    appdata.py         runtime settings (zaal/werkplek lists, mail template)
    planning.py        the email to planning, with the admin-editable template
    housekeeping.py    deleting old data
    demo.py            made-up colleagues and shifts for the pilot, removable in one go
    transaction.py     run_write (SERIALIZABLE, retried on conflicts), notification outbox
    sqlite_move.py     the one-off copy of the old SQLite file into Postgres
    errors.py          UserError
  web/
    session.py         current user, require_user/require_admin, CSRF origin check
    responses.py       render(), flash(), redirect(), run_action(), static cache busting
    routes/            public, auth, board, listings, account, admin
  templates/         Jinja2 pages; _macros.html holds the shift card
  static/            style.css (all styling), app.js (progressive enhancement), icon.svg
migrations/          Alembic migrations (run at container start); sqlite-archive/ = before Postgres
tests/               pytest, one file per area
docs/styleguide.html every class of style.css in the three themes (open in a browser)
```

**Dependency direction:** routes → services → models. Services never import from `web/`;
`shifts.py` imports nothing from the app. That keeps the rules testable without HTTP and
makes it obvious where a change belongs:

| You want to change… | Look in |
|---|---|
| a rule ("max 30 open listings", "only the owner can confirm") | `services/` |
| what a page shows or which form fields exist | `templates/` + the route in `web/routes/` |
| how it looks | `static/style.css` (check it in `docs/styleguide.html`) |
| a stored field | `models.py` + a migration (see below) |

## A request, step by step

Example: Sanne taps **Overnemen** on Daan's shift.

1. The browser POSTs `/listings/42/react` (a normal `<form>`, no JavaScript needed).
2. `SessionMiddleware` decodes the signed `ruilingen_session` cookie.
3. `guard` (main.py) checks `Origin`/`Sec-Fetch-Site`: a POST from another site gets a 403
   (CSRF protection on top of the `SameSite=Lax` cookie).
4. The route `web/routes/listings.py:react` gets its user from `require_user`, which loads
   the user and checks the cookie's `session_epoch` (so "log out everywhere" works).
5. It calls `run_action(…, listings.react, …)`, which runs the service inside
   `transaction.run_write`: a fresh SERIALIZABLE transaction, committed at the end, run again
   if Postgres cancels it for overlapping with another change.
6. `services/listings.py:react` validates (listing still open, not your own, not already
   reacted), inserts the reaction, and calls `notify(…, mail=True)` for Daan: an in-app
   notification row, plus an email queued on the session if Daan verified an address and mail
   is on. (Reactions are the only event that mails; everything else is bell-only.)
7. After the commit, queued mails go to a background task; the user gets a flash message
   ("Gereageerd.") and a `303` redirect back to the board (POST → redirect → GET, so a
   refresh never resubmits).
8. The GET renders `board.html`; `render()` adds the tab-bar counts and the bell.

A broken rule anywhere in a service raises `UserError("…")` with a Dutch message; the route
turns it into an error flash and the same redirect.

## Many requests at once

Each pod handles at most 12 requests at a time (`WaitForAConnection` in `main.py`); the rest
queue without holding anything. That's fewer than the 15 database connections per pod
(`db.py`), because a request that has a connection still needs a thread to finish: without the
limit a crowd could take every connection and every thread and wait for itself. `/healthz`
skips the queue, so Kubernetes doesn't restart a pod that is only busy. A request leaves the
queue once its answer is sent; mail that goes out afterwards doesn't keep others waiting.

## Frontend

- **Server-rendered.** Every page is complete HTML. Templates extend `base.html` (header, tab
  bar, flash messages, footer); `_macros.html` has the shift card used on every board: a
  `<details>` element whose two-line summary (day + time + type, then who + status) is the
  list view, and which opens on tap to show zaal/werkplek/opmerking and the actions. `_rows.html`
  has the lines of Profiel and Beheer: each shows its current value and opens in place, or goes to
  its own page (`/beheer/leden`, `/uitnodigen`, `/mail`, `/soorten`, `/zalen`).
- **No framework.** `static/app.js` (~300 lines) only does progressive enhancement:
  - *instant navigation*: the four tabs are fetched in the background after a page loads
    (with an `X-Prefetch` header) and links swap `<body>` in place instead of reloading. A
    background fetch never uses up flash messages (`render()` checks the header), and
    `/meldingen` and `/help` are never prefetched because opening them changes something;
  - *live boards*: while Geven or Nemen is on screen it asks `/live/…` every 5 seconds which
    cards are on it ([id, stamp] pairs) and fetches only the new and changed ones. Everyone
    shares one snapshot per pod per 2 seconds (`services/live.py`), so many open phones cost
    little. A card you have open is left alone, and what you're looking at stays in place;
  - *live bell*: every open page asks `/live/meldingen` once a second (one query per pod per
    0.8 s answers for everybody). On a change the bell counts up, a small message shows above the tabs, and Mijn
    or Meldingen is refreshed in place, unless you're filling in a form there;
  - filters apply on change; Geven/Nemen switches without a request; a dagdeel fills in typical times;
  - copy buttons, "are you sure?" dialogs, the theme button (light → dark → roze, cookie
    `theme`), the pill editor for zalen, werkplekken and soorten on Beheer.
  Without JavaScript everything still works with full page loads.
- **During a deploy** two releases run side by side. `style.css` and `app.js` have the hash of the
  static files in their address (`/assets/<hash>/…`); only the pod that has exactly those files lets
  them be cached. `app.js` sends its version along, and a page fetched from another release is
  refused (409), so it's opened in full (`main.py`).
- **Motion.** One system, at the end of `style.css`: `--t-press`, `--t`, `--t-page` and `--ease` for
  everything. What you tap shrinks or tints (never the browser's grey box), a choice fades to its
  colour, and pages move with view transitions: `app.js` sets `<html data-nav>` to `forward`,
  `back` (Beheer and the pages under it), `next`, `prev` (tabs), `switch` (Profiel, Help, …) or
  `fade`. A page load after a form cross-fades. "Reduce motion" leaves
  only the fades.
- **Styling.** All of it is in `static/style.css`: no inline styles (the CSP blocks them) and
  no hardcoded colours in rules. Design tokens (CSS variables) sit at the top. The dark and roze
  themes redefine the tokens under `[data-theme="dark"]` / `[data-theme="roze"]`. The server
  puts that attribute on `<html>` from the cookie, so there's no flash of the wrong theme. The
  theme selectors work on any element, which lets `docs/styleguide.html` show all three themes
  side by side. `tests/test_styleguide.py` checks that every class in the stylesheet appears in
  the style guide, that templates only use defined classes, and that nothing styles itself
  inline. System fonts only.
- **Home-screen app.** `GET /manifest.webmanifest` (a route, not a static file, because the test
  copy gets its own name "Ruilingen test" and amber icons) plus `<link rel="manifest">`,
  apple-touch-icon and `apple-mobile-web-app-*` tags in `base.html` make "add to home screen" open
  a standalone window. The PNG icons in `static/icons/` are drawn by `scripts/make_icons.py`
  (one-off; Pillow is not a dependency), which also writes the SVGs. Colleagues pick teal (default),
  rood or roze under App-icoon in Profiel: per device, in the `icon` cookie like `theme`. The
  manifest is fetched without cookies, so its URL carries the choice (`?icon=rood`; unknown means
  teal). The test copy ignores the choice and is always amber. `<meta name="theme-color">` follows the header colour of
  the stored theme (`THEME_COLORS` in `responses.py`, checked against `style.css` by a test; the
  theme button updates it). **There is deliberately no service worker**: it would cache pages and
  assets, and a release must reach everyone at once, so there is no offline mode and nothing to
  invalidate. Every page has the brand link and (when logged in) the tab bar, so the missing
  browser back button in standalone mode is never a dead end; safe areas use `env(safe-area-inset-*)`.
- **Caching.** Asset URLs carry `?v=<hash of all static files>`, so they're cached for a year
  and a deploy still reaches everyone at once. HTML is `no-store`.

## Login and security

There are no passwords. Ways in:

| How | Where | Notes |
|---|---|---|
| Invite link `/join/<code>` | group chat description, or extra links from Beheer | ask a unique name, then log in |
| One-time login link `/login/<token>` | Profiel → "Ander apparaat koppelen", or Beheer → Leden → Inloglink maken | single use, 20 min (admin: 24 h), stored hashed |
| Login link by mail | `/login`, "Mail me een inloglink" | only to a confirmed address; the page answers the same for an unknown one; 5 links per person per hour, 20 requests per IP per 10 min |
| `python -m app.cli admin-link "Name"` | server shell | bootstrap the first admin |

- **Guessing:** `services/ratelimit.py` counts failed `/join` and `/login/<token>` attempts per
  client IP (10 per 10 minutes, failures only) and then answers "Te veel pogingen". The
  attempts are rows in `login_failures`, so both pods count the same ones.
- **Session:** signed cookie (`SESSION_SECRET`), rolling 365 days, `HttpOnly`, `Secure`,
  `SameSite=Lax`. It contains the user id and `session_epoch`; bumping the epoch logs out
  every device.
- **Link previews:** opening a one-time link only shows a button; the POST consumes it. Chat
  apps that "open" links for a preview can't burn them.
- **Admin links** are always single use and valid 24 hours, whatever the form says.
- **Headers:** strict CSP (`'self'` only, no inline scripts or styles), `nosniff`,
  `frame-ancestors 'none'`, `Referrer-Policy: same-origin`.
- **Open redirects:** `?next=` only accepts local paths (`safe_next`).
- **Behind the tunnel:** uvicorn runs with `--proxy-headers`, so `request.client.host` is the
  real client IP from `X-Forwarded-For`.
- **Privacy:** only a name is required; email is optional, for notifications and login links. An
  address is never shown in full in Beheer or Profiel, and failed mail is logged without it. The one
  exception is the Cc of the mail to planning, for the two people of a swap. Old listings,
  notifications and tokens are deleted after `RETENTION_DAYS` (housekeeping loop in
  main.py). Members (or admins) can delete an account with everything in it.

## Who was first, and concurrency

Colleagues care about order, so it's made unambiguous and enforced by the database:

- **Posting rank (#1, #2, …)** on the boards is the order of `listings.created_at` among the
  shifts of the same day and dagdeel ("zaterdag avond"; the default order there, "Op starttijd"
  is the option), computed before filtering (`board.places`), so a filter never renumbers. A
  request for "hele dag" has a card, with its own number, under each dagdeel.
- **Reactions** are ordered by `(created_at, id)`; the owner sees them as #1, #2, … but may
  pick any of them.
- **One reaction per person per listing** is a partial unique index (`uq_reaction_pending`,
  only on pending reactions), so a double tap can't create two.
- **Unique names** (ignoring capitals) are a unique index on `lower(name)`; two people joining
  with the same name at the same moment get one account and one friendly "al in gebruik".
- **A login link works once,** also when it's tapped on two devices at the same moment
  (`UPDATE … WHERE used_at IS NULL`).
- **A shift can only be given away once.** `listings.accept` flips the listing with
  `UPDATE … WHERE status = 'open'` and the reaction with `… WHERE status = 'pending'`; if
  either affects zero rows, someone else was faster and the user gets a clear message.
- **Invite links with a use limit** are counted the same way (`UPDATE … WHERE uses < max`).
- **Transactions:** `run_write` runs every change SERIALIZABLE: Postgres guarantees the result
  is as if the changes ran one after the other, so a change's checks ("still open?") and its
  writes see the same data. When two changes overlap in a way that would break that, Postgres
  cancels one (error `40001`) and `run_write` runs it again on fresh data (for up to 8 seconds,
  with growing random waits); the second time it sees the new state and the user gets the normal
  message. Page loads read in the default READ COMMITTED and are never cancelled.
  `tests/test_concurrency.py` races a crowd through the real app: reacting to one shift, double
  taps, the owner confirming every reaction at once, posting at once, joining with one name,
  one login link on many devices.
- **Which writes use `run_write`:** every change that checks something before it writes. A
  single unconditional update (mark notifications read, hide the help banner) commits directly.

**Two pods.** Production runs two app pods, replaced one at a time on a deploy. Work that only
one of them may do takes a Postgres advisory lock (ids in `app/db.py`): migrations at start
(the second pod waits, then finds nothing to do) and the cleanup loop (the second pod skips
that round). Nothing that must be shared lives in a process: sessions are signed cookies and
the rate limiter counts in a table.

## Swaps (ruilen)

An offer has a `mode`: **give** (anyone can take it), **trade** (a reaction must carry a shift
back) or **both**. A swap offer can say what the poster would like back (a date range and/or
types); that's a hint only, a proposal outside it is allowed and the owner sees a small
"buiten je wens" note. The reactor types the returned shift in (including its date) or picks one
of their own open offers (`offer_listing_id`); in that case that offer is taken down when the
owner confirms. Confirming works exactly as for a plain reaction (one conditional UPDATE,
so it can't happen twice), and `listings.Deal.return_shift` carries the second shift to "Mijn"
and to the planning mail. A swap proposal is still a reaction: it's ordered by time, shows up
in "Mijn" for the owner and is the one event that sends an email.

## The email to planning

When a swap (or give-away) is confirmed, "Mijn" shows a ready-made email (`services/planning.py`): **To**
planning (`PLANNING_EMAIL`), **Cc** both colleagues if they have an address, subject and body
from a template. Admins edit the templates on Beheer (one for a shift given away, one for a real swap with
two shifts) with placeholders such as `{gever}`, `{nemer}`, `{datum}`, `{details}` and, for a
swap, `{datum_terug}`, `{details_terug}`. The app doesn't send it: **Mail naar planning** opens the
colleague's own mail app with everything filled in (a `mailto:` link), so planning keeps
getting it from a colleague. **Verstuurd** records that it was sent and tells the other one.

## Data changes and migrations

The schema is managed with Alembic (`migrations/`). The container runs
`alembic upgrade head` before starting (under an advisory lock, so two pods don't migrate at
once), and migrations only go forward.

**Every migration must also work for the release before it.** A deploy replaces the two pods
one at a time, so for a minute the old release runs on the new schema. Add things first
(a nullable column, or one with a default; a new table) and only start relying on them in the
same or a later release; stop using a column in one release and drop it in the next. A rename
is "add the new column, copy, use it", then a later "drop the old one".

1. Change `app/models.py`.
2. `.venv/bin/alembic revision --autogenerate -m "what changed"` and **read the result**:
   replace `app.models.UTCDateTime(timezone=True)` by `sa.DateTime(timezone=True)` (migrations
   must not import the app)
   and add any data migration by hand.
3. Extend `tests/test_migrations.py` if existing rows are transformed (it runs the migrations
   on a scratch Postgres database).
4. Run `.venv/bin/python -m scripts.dump_schema` and commit the regenerated `docs/schema.sql`
   and `docs/erd.md` (a test fails if you forget).
5. Note it as a schema change in `CHANGELOG.md` (a rollback then needs a database restore).

Until December 2026 the app ran on a SQLite file; its migrations are kept in
`migrations/sqlite-archive/`, and `migrations/versions/` starts again with one Postgres
baseline. `python -m app.cli migrate-from-sqlite` copied the old data across once
(`services/sqlite_move.py`, deploy/README.md).

## Testing

```bash
docker compose up -d db      # once: the local Postgres (with a ruilingen_test database)
.venv/bin/pytest -q          # ~120 tests, about half a minute
```

Tests run against the `ruilingen_test` database (Postgres, like production; `TEST_DATABASE_URL`
to use another) with the real app (`TestClient`), logging in as made-up colleagues
(`tests/conftest.py`). The tables are created once and emptied before every test. One file per area: `test_auth`, `test_listings`,
`test_trades`, `test_board`, `test_account`, `test_admin`, `test_planning`, `test_pages`,
`test_tidy` (housekeeping, preferences, rate limits), `test_demo`,
`test_concurrency` (many colleagues racing for the same shift, through HTTP and threads),
`test_load_seed`, `test_migrations` (the baseline on Postgres, the move from SQLite),
`test_schema_docs` and `test_styleguide`.

**Load test:** [`loadtest/README.md`](../loadtest/README.md): Locust with 50 simulated colleagues
(locally, through Cloudflare against the test copy, or as a Job inside the cluster), test users
from `scripts/seed_load.py`, and what counts as fast enough.
CI runs lint (ruff), the tests, and `alembic check` (models and migrations agree) against a
Postgres service container on every push and pull request.
