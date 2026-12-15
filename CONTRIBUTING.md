# Contributing

Thanks for wanting to help! Ruilingen is a small app used by real colleagues, so every change
goes through the owner: **only @cecedabro merges pull requests and makes releases.** You can
change anything you like on your own computer, and propose it with a pull request.

**The short version:** make a branch from `dev`, change things, open a pull request into `dev`.
The owner reviews it, merges it, tries it on the test copy, and later releases it to the live
app. You never push to `dev` or `main` yourself, so you can't break anything.

> **Cloned the project before 15 December 2026?** Back then everything happened on `main`. Now
> work starts from `dev`. Run this once in your project folder:
> ```bash
> git fetch origin
> git switch dev                                    # creates your local dev from GitHub's
> .venv/bin/pip install -r requirements.lock -e '.[dev]'   # the libraries are pinned now
> ```
> Already made changes on your old `main`? Put them on a branch first, see
> ["I made changes on the wrong branch"](#when-git-gets-in-the-way).

By contributing you agree that your contribution is released under the project's
[MIT license](LICENSE).

- [Run it on your computer](#run-it-on-your-computer)
- [A first tour](#a-first-tour)
- [Where things go](#where-things-go)
- [Styling](#styling)
- [How a change gets to the live app](#how-a-change-gets-to-the-live-app)
- [Making a change, step by step](#making-a-change-step-by-step)
- [When git gets in the way](#when-git-gets-in-the-way)
- [Privacy rules for this repository](#privacy-rules-for-this-repository)

## Run it on your computer

You need **git**, **Python 3.12 or newer** (`python3 --version`) and **Docker** (Docker
Desktop on a Mac or Windows) for the database. No Node, nothing else.

```bash
git clone https://github.com/cecedabro/ruilingen-portaal.git
cd ruilingen-portaal
docker compose up -d db                    # the database (Postgres), in the background
python3 -m venv .venv                      # a private Python environment for this project
.venv/bin/pip install -r requirements.lock -e '.[dev]'   # the app's libraries + test tools
cp .env.example .env                       # local settings: no real mail, the local database
.venv/bin/alembic upgrade head             # creates the tables
.venv/bin/python -m scripts.seed_demo      # optional: made-up colleagues and shifts
.venv/bin/uvicorn app.main:app --reload    # starts the app at http://localhost:8000
```

The database keeps running in the background (also after a restart of your computer, if Docker
starts with it); `docker compose stop` stops it, `docker compose up -d db` starts it again.

**Only want to look around, not change code?** `docker compose up --build` runs the database and
the app together at http://localhost:8000, no Python needed. Log in with
`docker compose exec app python -m app.cli admin-link "Jouw Naam"`.

Leave that last command running. `--reload` restarts the app every time you save a Python file.
Templates and CSS changes only need a browser refresh.

**Log in.** Open a second terminal in the same folder and run:

```bash
.venv/bin/python -m app.cli admin-link "Jouw Naam"
```

It prints a one-time link. Open it, tap the button, and you're logged in as an admin, with
access to Beheer. To be a normal colleague instead, run `.venv/bin/python -m app.cli join-link`
and join with any name.

**Try it as two people.** Reacting and confirming need two accounts. Open a private window
(or another browser), join there with the `join-link` under a different name, and react to your
own shift.

**On Windows**, use `.venv\Scripts\` instead of `.venv/bin/` (for example
`.venv\Scripts\pip install -r requirements.lock -e ".[dev]"`) and `copy` instead of `cp`.

**Starting over.** Stop the app, run `docker compose down -v` (throws the database away),
`docker compose up -d db`, and run the `alembic` and `seed_demo` lines again.

### If something doesn't work

| What you see | What to do |
|---|---|
| `python3: command not found`, or a version below 3.12 | install Python from python.org (on a Mac also via Homebrew: `brew install python`) |
| `No module named …` | run `.venv/bin/pip install -r requirements.lock -e '.[dev]'` again, from the project folder |
| `seed_demo` refuses to run | the database already has people in it; start over (see above) |
| `Address already in use` | the app is already running in another terminal, or use `--port 8001` |
| `connection refused` on port 5432 | the database isn't running: `docker compose up -d db` (is Docker started?) |
| `port is already allocated` for 5432 | another Postgres uses that port: `DB_PORT=5433 docker compose up -d db`, and use `5433` in `.env`'s `DATABASE_URL` and in `TEST_DATABASE_URL` (see the tests below) |
| The login link says it expired | links are single use and short-lived; run `admin-link` again |
| A POST gives "403" | open the app as `http://localhost:8000`, not `127.0.0.1`: the form check compares the address with `BASE_URL` in `.env` |

## A first tour

1. **Use the app** for a few minutes: post a shift (Plaatsen), react to one from your second
   window, confirm it in Mijn, and look at the planning mail. Then open Beheer.
2. **Open the style guide**, [docs/styleguide.html](docs/styleguide.html), straight from the
   folder in your browser. It shows every building block of the screens in all three themes.
3. **Read [docs/architecture.md](docs/architecture.md)**, at least "The short version", the code
   map and "A request, step by step". It follows one tap from the phone down to the database.
4. **Run the tests:** `.venv/bin/pytest -q` (with the database running). They take about half a
   minute and use their own database, `ruilingen_test`, which they empty between tests; your
   own data in `ruilingen` stays. Another address? Set `TEST_DATABASE_URL`. Reading a test file
   is a quick way to see how an area works.

## Where things go

The app has three layers, and each kind of change has one place:

```
app/web/routes/   thin: read the form, call a service, redirect   (HTTP lives only here)
app/services/     the rules: "only the owner can confirm", "max 30 open shifts"
app/models.py     the database tables
```

| You want to change… | Look in |
|---|---|
| a rule | `app/services/<area>.py`. Break a rule with `raise UserError("Dutch message")` |
| what a page shows, or a form field | `app/templates/<page>.html` + its route in `app/web/routes/<area>.py` |
| how something looks | `app/static/style.css` only (see [Styling](#styling)) |
| a small behaviour in the browser | `app/static/app.js`, as an extra only: the page must also work without it |
| text or lists that admins should be able to change | `app_settings` via `app/services/appdata.py`, never hardcoded |
| a stored field | `app/models.py` + a migration (see "Data changes and migrations" in the architecture doc) |
| a test | `tests/test_<area>.py`, with helpers in `tests/helpers.py` and `tests/conftest.py` |

Forms always do POST → redirect → GET, so a refresh never submits twice. Writes that can clash
(two people confirming at the same moment) go through `services.transaction.run_write`.

## Styling

All styling lives in **one file**, [app/static/style.css](app/static/style.css). There are no
inline `style=""` attributes and no `<style>` blocks. The browser wouldn't apply them anyway,
because the security policy blocks inline styles.

- **Design tokens:** colours, radii and fonts are CSS variables at the top of the file
  (`--accent`, `--surface`, `--r`, …). A rule uses `var(--token)` and never a hex colour, so a
  theme only has to change the tokens.
- **Themes:** light is the default. Dark (`[data-theme="dark"]`) and roze
  (`[data-theme="roze"]`) redefine the tokens. Roze also has a few shape tweaks at the bottom of
  the file. Roze changes only colours and shapes, never layout.
- **Style guide:** [docs/styleguide.html](docs/styleguide.html) shows every class in all three
  themes side by side, using the real stylesheet. Open it in a browser and refresh after a CSS
  change. If you add a class to `style.css`, add an example to the style guide: a test
  (`tests/test_styleguide.py`) fails otherwise. The same test also catches templates that use
  a class the stylesheet doesn't define.
- **Lean:** system fonts, no CSS or JavaScript framework, nothing loaded from other websites.

## How a change gets to the live app

```mermaid
flowchart LR
    A([your branch]) -->|pull request| B[dev]
    B -->|automatic| C([test.ruilingen.app])
    B -->|"Release" pull request| D[main]
    D -->|tag vX.Y.Z| E([ruilingen.app])
```

| Branch | What it is | Who changes it |
|---|---|---|
| your branch (e.g. `filter-tijd`) | your work in progress; break it as much as you like | you |
| `dev` (the default) | finished, reviewed work, waiting to be released | merged pull requests only |
| `main` | exactly what's live on ruilingen.app | the owner, when releasing |

1. **Your branch → `dev`:** you open a pull request. CI runs the tests and the owner reviews it.
   When it's merged, the test copy (test.ruilingen.app) updates by itself within a few minutes.
   An open pull request is *not* on the test copy yet, so try your change locally first (see
   above). [The test copy](#the-test-copy-testruilingenapp) below explains how to get in.
2. **`dev` → `main` → live:** when `dev` has been on the test copy for a while and looks good,
   the owner releases it: a "Release x.y.z" pull request from `dev` into `main`, then a version
   tag. Only the tag changes the live app. The steps are in
   [deploy/README.md](deploy/README.md#releasing).

So a merged pull request is not live yet. That's on purpose: the live app is used during real
shifts, and every release is tried on the test copy first.

### The test copy (test.ruilingen.app)

A second Ruilingen with made-up colleagues and shifts. A "Testomgeving" banner and an amber
tab icon tell it apart from the real app. Nothing you do there reaches real people:
it sends no mail and has its own database.

**What's on it:** always the newest `dev`. Every merged pull request shows up there by itself,
about 2–5 minutes after the merge (CI builds an image, then the homelab picks it up). Open
pull requests are not on it.

| You want to… | Where |
|---|---|
| try your own unfinished change | your computer (`http://localhost:8000`) |
| see a merged change running on a real server, on your phone | test.ruilingen.app |
| see what colleagues use | ruilingen.app (only released versions) |

**Getting in** takes two steps, both arranged by the owner:

1. **Past the gate.** The whole site sits behind Cloudflare Access, so strangers can't even
   see it. Ask the owner to add your email address to the test copy's allow list. Then open
   https://test.ruilingen.app, enter that address, and type in the one-time code Cloudflare
   mails you. You stay signed in on that device for a while.
2. **Into the app.** Past the gate you see the normal Ruilingen login page. Ask the owner for
   a join link (to be a colleague) or a login link for a beheerder account (to try Beheer).
   The owner makes them in the test copy's Beheer page or with `kubectl -n ruilingen-test exec
   deploy/ruilingen-test -- python -m app.cli join-link` (or `admin-link "Naam"`).

**Good to know**
- Data on the test copy is thrown away whenever the owner wants a fresh start. Don't keep
  anything there you'd miss.
- Use made-up names on the test copy too: it's on the internet, even if behind a gate.
- Something broken on test after a merge? Say so on the pull request, or open a new one with
  the fix. The live app isn't affected until the next release.

## Making a change, step by step

### Once: get access

- **Colleagues who help regularly:** ask the owner to add you as a collaborator on GitHub (role
  *Write*). Then you can push branches to this repository. You still can't push to `dev` or
  `main` directly; those only take reviewed pull requests.
- **Anyone else:** click **Fork** on GitHub and push your branches to your fork. Pull requests
  work the same way. CI on a first pull request from a fork waits for the owner's approval.
- **The test copy:** optional; see [The test copy](#the-test-copy-testruilingenapp) for how to
  get in.

### Every change

```bash
# 1. Start from the newest dev
git switch dev
git pull

# 2. A branch for this change (short name, what it's about)
git switch -c filter-tijd

# 3. Change things, try them in the app (http://localhost:8000), then check
.venv/bin/ruff check . && .venv/bin/ruff format .
.venv/bin/pytest -q

# 4. Save your work (as often as you like)
git add -A
git commit -m "Filter op begintijd"

# 5. Send the branch to GitHub
git push -u origin filter-tijd        # with a fork: your fork's remote instead of origin
```

**6. Open the pull request.** GitHub shows a "Compare & pull request" button after the push (or
run `gh pr create --base dev`). Check that the base branch is **`dev`**. The description template
asks what you changed and how you tried it. Screenshots help for anything visible.

**7. Review.** CI runs the tests on your pull request; a red cross means something to fix (click
*Details* to see what). The owner may ask for changes: make them on the same branch, commit and
`git push` again, and the pull request updates itself.

**8. After the merge.** Clean up and start the next change from the new `dev`:
```bash
git switch dev
git pull
git branch -d filter-tijd
```

### Good to know
- One pull request per change: small ones get reviewed and merged faster.
- New behaviour gets a test.
- Changed a dependency in `pyproject.toml`? Regenerate the lock file:
  `uv pip compile pyproject.toml --universal --python-version 3.13 --no-header -o requirements.lock`
  (CI checks it; the image installs exactly what's in the lock file).
- A database change needs a migration, regenerated schema docs (`python -m scripts.dump_schema`)
  and a note in `CHANGELOG.md` under "Unreleased". The live app runs two copies that are updated
  one after the other, so for a moment the old version runs on the new database: a migration
  must not break the version before it. Add a column first, remove it in a later release
  ("Data changes and migrations" in [docs/architecture.md](docs/architecture.md)).
- Screen text is Dutch. Code, comments and docs are English.
- Not sure whether an idea fits? Open an issue first, or ask the owner. Small and boring wins:
  the app has to work for colleagues on a busy shift, on any phone.

## When git gets in the way

| Situation | What to do |
|---|---|
| **I made changes on the wrong branch** (`dev` or `main`) and haven't committed | `git switch -c my-change` takes the changes along to a new branch |
| …and I already committed them on `dev` | `git switch -c my-change` (keeps the commits), then `git switch dev && git reset --hard origin/dev` |
| …and I already committed them on the old `main` | `git switch -c my-change`, then `git rebase --onto origin/dev origin/main my-change` |
| **`git push` is refused for `dev` or `main`** | expected: push your own branch and open a pull request |
| **My pull request says "This branch is out-of-date"** or has conflicts | `git switch my-change && git pull origin dev`, fix the files git marks, `git add -A && git commit`, `git push` |
| **CI is red** | open *Details* on the pull request; run the same check locally (`ruff`, `pytest`) |
| **I want to throw my local changes away** | `git restore .` (changed files) or `git switch dev && git branch -D my-change` (a whole branch) |
| **`git pull` says the branches have diverged** on `dev` | you have commits on `dev` that belong on a branch: see the second row |

## Privacy rules for this repository

This repository is public. Never commit real names, email addresses, rosters, room names or
anything that identifies the employer. Use made-up example data (`@voorbeeld.nl`,
"Grote Zaal", "Sanne de Vries"). Real values live in the live database (admin settings) or in
the cluster's secrets, never in the code.
