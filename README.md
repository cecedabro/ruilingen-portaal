# Ruilingen

A small web app where front-of-house colleagues swap shifts, instead of a busy WhatsApp group.
Live at **https://ruilingen.app** (a pilot on a home server: if it's down, use the group chat).

Want to help, or just look around? You can run the whole app on your own computer in about five
minutes, with made-up colleagues and shifts. Nothing you do there touches the real app.

- **[Run it on your computer](CONTRIBUTING.md#run-it-on-your-computer)**
- **[How to get a change in](CONTRIBUTING.md#making-a-change-step-by-step)**: work on a branch,
  open a pull request into `dev`; the owner tries it on a test copy and releases it.
- **[The test copy](CONTRIBUTING.md#the-test-copy-testruilingenapp)**: test.ruilingen.app runs
  the newest `dev` with made-up data; ask the owner for access.

## What it does

- **Geven / Nemen:** two boards, one for shifts given away and one for shifts people are looking
  for. Each shift shows who posted first for that part of the day (#1, #2, …). You can filter by type, day,
  dagdeel, zaal and whether it's still free.
- **Give away or swap:** a shift can be given away, swapped ("ruil": you say what you'd like back
  and others offer one of their shifts), or both.
- **React and confirm:** anyone can react. The poster sees the reactions in order and picks one.
  Once confirmed, a ready-made email to planning is one tap away. It's sent from the colleague's
  own mail app, using a template that admins can edit.
- **Joining:** only through an invite link (the main one is in the group chat description).
  You give a name, nothing else: no password, no email.
- **Beheer** (admins): invite links, members, the types of shift, zalen and werkplekken, the
  planning mail template, and removing shifts.
- **Three themes:** light, dark and roze, switched with one button in the header.

The app is in Dutch. Code, comments and docs are in English.

## How it's built

Deliberately small and boring, so it's easy to understand and hard to break:

- **Python** with [FastAPI](https://fastapi.tiangolo.com/). The server renders plain HTML pages
  with [Jinja2](https://jinja.palletsprojects.com/) templates. There's no separate frontend app.
- **Postgres**, through SQLAlchemy. Alembic handles database changes. Locally it runs in
  Docker (`docker compose`).
- **One stylesheet** ([app/static/style.css](app/static/style.css)) and one small script
  ([app/static/app.js](app/static/app.js)) that only makes things faster. Every page also works
  without JavaScript.
- **Hosting:** two app containers and a Postgres container on a home Kubernetes cluster, behind
  a Cloudflare tunnel. A git tag
  `vX.Y.Z` releases a new version.

## Find your way around

| Start here | |
|---|---|
| [CONTRIBUTING.md](CONTRIBUTING.md) | run it locally, then the step-by-step way to make a change: branch → pull request into `dev` → test copy → release |
| [docs/architecture.md](docs/architecture.md) | how it works: code map, what happens on a tap, security, concurrency |
| [docs/styleguide.html](docs/styleguide.html) | every button, card and form in all three themes (open it in a browser) |
| [docs/database.md](docs/database.md) | every table and column, status flows, what's deleted when |

| Reference | |
|---|---|
| [docs/erd.md](docs/erd.md), [docs/schema.sql](docs/schema.sql) | the database as a diagram and as SQL (generated) |
| [deploy/README.md](deploy/README.md) | how it runs on the cluster and how releases deploy |
| [docs/runbook.md](docs/runbook.md) | when something goes wrong: outage, bad release, restoring a backup |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each release |
| [docs/open-questions.md](docs/open-questions.md) | product decisions and their defaults |
| [docs/brief.md](docs/brief.md), [docs/prototype.html](docs/prototype.html) | the original brief and the first clickable prototype (history) |

## License

[MIT](LICENSE): free to use, study, change and share. Suggestions and changes are welcome:
see [CONTRIBUTING.md](CONTRIBUTING.md).
