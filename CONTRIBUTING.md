# Contributing

Thanks for wanting to help! Ruilingen is a small app used by real colleagues, so every change
goes through the owner: **only @cecedabro merges pull requests and makes releases.** You can still
change anything you like on your own computer, and propose it with a pull request.

By contributing you agree that your contribution is released under the project's
[MIT license](LICENSE).

- [Run it on your computer](#run-it-on-your-computer)
- [A first tour](#a-first-tour)
- [Where things go](#where-things-go)
- [Styling](#styling)
- [Making a change](#making-a-change)
- [Privacy rules for this repository](#privacy-rules-for-this-repository)

## Run it on your computer

You need **git** and **Python 3.12 or newer** (`python3 --version`). Nothing else: no Node,
no Docker, no database server. The database is a single file that gets created for you.

```bash
git clone https://github.com/cecedabro/ruilingen-portaal.git
cd ruilingen-portaal
python3 -m venv .venv                      # a private Python environment for this project
.venv/bin/pip install -e '.[dev]'          # the app's libraries, plus the test tools
cp .env.example .env                       # local settings: no real mail, local database
.venv/bin/alembic upgrade head             # creates ruilingen.db
.venv/bin/python -m scripts.seed_demo      # optional: made-up colleagues and shifts
.venv/bin/uvicorn app.main:app --reload    # starts the app at http://localhost:8000
```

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
`.venv\Scripts\pip install -e ".[dev]"`) and `copy` instead of `cp`.

**Starting over.** Stop the app, delete `ruilingen.db`, and run the `alembic` and `seed_demo`
lines again.

### If something doesn't work

| What you see | What to do |
|---|---|
| `python3: command not found`, or a version below 3.12 | install Python from python.org (on a Mac also via Homebrew: `brew install python`) |
| `No module named …` | run `.venv/bin/pip install -e '.[dev]'` again, from the project folder |
| `seed_demo` refuses to run | the database already has people in it; start over (see above) |
| `Address already in use` | the app is already running in another terminal, or use `--port 8001` |
| The login link says it expired | links are single use and short-lived; run `admin-link` again |
| A POST gives "403" | open the app as `http://localhost:8000`, not `127.0.0.1`: the form check compares the address with `BASE_URL` in `.env` |

## A first tour

1. **Use the app** for a few minutes: post a shift (Plaatsen), react to one from your second
   window, confirm it in Mijn, and look at the planning mail. Then open Beheer.
2. **Open the style guide**, [docs/styleguide.html](docs/styleguide.html), straight from the
   folder in your browser. It shows every building block of the screens in all three themes.
3. **Read [docs/architecture.md](docs/architecture.md)**, at least "The short version", the code
   map and "A request, step by step". It follows one tap from the phone down to the database.
4. **Run the tests:** `.venv/bin/pytest -q`. They take a few seconds and use their own temporary
   database. Reading a test file is a quick way to see how an area works.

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

## Making a change

1. **Fork** the repo on GitHub (or create a branch if you have access) and make your change there.
2. **Check it locally:**
   ```bash
   .venv/bin/ruff check . && .venv/bin/ruff format .   # lint + format
   .venv/bin/pytest -q                                 # tests
   ```
3. **Open a pull request** against `dev` (the default branch) and say what you changed and why. Screenshots help
   for anything visible. CI runs lint, tests and a migration check. CI from first-time
   contributors waits for the owner's approval before it runs.
4. **Review:** the owner reviews every pull request (`.github/CODEOWNERS`). A pull request can
   only be merged with their approval and green CI.
5. **Test, then release:** a merge into `dev` goes to the test copy (test.ruilingen.app, owner
   only) within a few minutes. The live app only changes when the owner releases: `dev` is merged
   into `main` and `main` gets a `vX.Y.Z` tag (see [deploy/README.md](deploy/README.md#releasing)).

```
your branch ──PR──► dev ──► test.ruilingen.app
                     └──release PR──► main ──tag vX.Y.Z──► ruilingen.app
```

Good to know:
- New behaviour gets a test.
- Changed a dependency in `pyproject.toml`? Regenerate the lock file:
  `uv pip compile pyproject.toml --universal --python-version 3.13 --no-header -o requirements.lock`
  (CI checks it; the image installs exactly what's in the lock file).
- A database change needs a migration, regenerated schema docs (`python -m scripts.dump_schema`)
  and a note in `CHANGELOG.md`.
- Screen text is Dutch. Code, comments and docs are English.
- Not sure whether an idea fits? Open an issue first. Small and boring wins: the app has to
  work for colleagues on a busy shift, on any phone.

## Privacy rules for this repository

This repository is public. Never commit real names, email addresses, rosters, room names or
anything that identifies the employer. Use made-up example data (`@voorbeeld.nl`,
"Grote Zaal", "Sanne de Vries"). Real values live in the live database (admin settings) or in
the cluster's secrets, never in the code.
