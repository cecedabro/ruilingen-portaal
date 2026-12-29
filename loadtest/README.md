# Load test

Does Ruilingen stay correct and quick when ~50 colleagues post, take and swap shifts at the
same moment? And does the homelab keep up? Two tools answer that:

| | What | Where |
|---|---|---|
| **Race tests** | many threads hit the same shift at once; exactly one wins, the rest get a clean Dutch message, no 500s, no duplicates | `tests/test_concurrency.py`, runs in CI with `pytest` |
| **Load test** | 50 simulated colleagues use the app for 3 minutes; response times and error rate | [Locust](https://locust.io), `loadtest/locustfile.py` |

Everything here uses made-up accounts ("Load 01" … "Load 50", no email) and **never touches
the live app**: `scripts/seed_load.py` refuses to run unless you pass
`--this-is-a-test-database` *and* the app is local or a test copy with an `ENVIRONMENT_LABEL`
banner. Nothing in this folder is part of the app image.

## What a simulated colleague does

It logs in once with its own one-time login link, then, with 1–4 s between actions (a real
person is slower; this is a busy evening squeezed together):

| Weight | Action |
|---|---|
| 30 / 12 / 15 / 3 | open Geven (`/aangeboden`), Nemen (`/gezocht`), Mijn, Meldingen |
| 8 | take a shift: "Overnemen" on a random give-away |
| 3 | propose a swap ("Ruil voorstellen" / "Ik heb er een") with a typed-in shift |
| 5 | post a shift (75 % offers, 25 % requests); with 20 open, take one down instead |
| 4 | confirm (or sometimes decline) a reaction on their own shift |
| 2 | withdraw a reaction |
| 3 | **roster release**: open Plaatsen, then post a shift at the same instant as everyone else who picked it (halfway between two rushes) |
| 4 | **rush**: wait for the next 20-second mark and react to *that window's* rush shift together with everyone else who picked it; its owner confirms a moment later, while late reactions still arrive |

Like a phone, every POST is answered with a redirect that is then fetched, and after every full
page load the other tabs are fetched in the background with `X-Prefetch` (what `app.js` does).
That prefetching is about three quarters of all requests; `PREFETCH=0` turns it off.

A broken rule is a normal redirect with an error message. The messages that mean "someone else
was faster" ("Deze dienst is net aan iemand anders gegeven.", "Je hebt hier al op
gereageerd.", …) are correct answers under load and only counted. Any other error message, any
status other than 200/303, or a redirect to the login page counts as a failure. At the end,
Locust prints how often each outcome happened.

## What "good enough" means

For ~50 colleagues, measured over the 3-minute hold:

| | Target | Why |
|---|---|---|
| Server errors (5xx) and failures | **0** | anything else is a bug |
| p95 of page loads (GET) | **< 500 ms** | still feels instant on a phone |
| p95 of actions (POST) | **< 300 ms** | a tap must not feel stuck |
| p99 of everything | < 1 s | |
| `seed_load --check` after the run | "consistent" | no shift given away twice, no reaction left waiting on a taken shift |

The default profile (1–4 s think time, prefetching on) is several times busier than a real
evening; at the realistic pace (`WAIT_MIN=5 WAIT_MAX=15`) these targets should hold easily. If
the fast profile misses them while the realistic one meets them, the app has headroom but not
much.

## 1. Locally (quick check)

```bash
# once: Locust in its own environment, so it never ends up in the app's dependencies
python3 -m venv loadtest/.venv
loadtest/.venv/bin/pip install -r loadtest/requirements.txt
```

Start the app like production does: one worker, no `--reload`, no dev mode (dev mode re-hashes
the static files on every page). Use a separate database (in the compose Postgres) and port:

```bash
docker compose up -d db
docker compose exec db createdb -U ruilingen ruilingen_load   # once
export DATABASE_URL=postgresql+psycopg://ruilingen:ruilingen@localhost:5432/ruilingen_load BASE_URL=http://localhost:8765 DEV_MODE=false MAIL_BACKEND=none
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --port 8765 --workers 1 --no-access-log
```

In a second terminal, with the same `export` line:

```bash
.venv/bin/python -m scripts.seed_load --this-is-a-test-database        # writes loadtest/users.json
loadtest/.venv/bin/locust -f loadtest/locustfile.py --host http://localhost:8765 --headless --only-summary
.venv/bin/python -m scripts.seed_load --this-is-a-test-database --check
```

Drop `--headless --only-summary` for Locust's web UI with live charts (http://localhost:8089).
Add `--csv loadtest/results/run` to keep the numbers.

**Every run needs a fresh `seed_load`:** login links are single use. Seeding again deletes the
previous load users with everything of theirs, so each run starts from the same board.

### Settings (environment variables for Locust)

| Variable | Default | |
|---|---|---|
| `USERS`, `RAMP`, `HOLD` | all in users.json, 10, 180 | colleagues, seconds to start them all, seconds at full strength |
| `WAIT_MIN`, `WAIT_MAX` | 1, 4 | seconds between two actions of one colleague |
| `RUSH_SECONDS` | 20 | seconds between rushes |
| `PREFETCH` | 1 | 0 = don't imitate app.js's background tab loads |
| `USERS_FILE` | `loadtest/users.json` | |
| `ORIGIN` | (none) | send this `Origin` on POSTs; must then equal the app's `BASE_URL` |
| `CF_ACCESS_CLIENT_ID`, `CF_ACCESS_CLIENT_SECRET` | (none) | Cloudflare Access service token, see below |

`seed_load` options: `--users 50 --shifts-each 3 --rush 30 --hours 12`, `--check`, `--remove`.
The board size matters most for speed (see "Results"): 50 users × 3 shifts + 30 rush shifts
is about 160 open shifts on Geven, more than a real board.

### The rate limiter

`/login/<token>` counts *failed* attempts per IP (10 in 10 minutes, then "Te veel pogingen"),
and all simulated colleagues share one IP. A successful login doesn't count, so a fresh
`users.json` never trips it. A spent or expired token does: the locustfile therefore stops the
whole run at the first failed login ("login failed (re-run seed_load)") instead of trying the
other 49. If you do trip it, restart the app (the counter is in memory) or wait 10 minutes.

## 2. Against the test copy, through Cloudflare

This measures what a colleague's phone sees: Cloudflare, the tunnel, the cluster, the app.
test.ruilingen.app is behind Cloudflare Access, so Locust needs a **service token**. Only the
owner creates it; it is a secret: keep it in your password manager, never in this repository,
a file in it, or a chat.

**Once (owner, Cloudflare dashboard → Zero Trust):**
1. *Access → Service auth → Service Tokens → Create Service Token*, name `ruilingen-loadtest`,
   duration e.g. 1 month. Copy the Client ID and Client Secret into your password manager (the
   secret is shown only once).
2. *Access → Applications →* the application for `test.ruilingen.app` *→ Policies → Add a
   policy*: name `loadtest`, **Action: Service Auth**, Include: *Service Token* =
   `ruilingen-loadtest`. Save. (Keep the existing "allow the owner" policy.)
3. If Bot Fight Mode or a rate-limiting rule is on for the zone, ~25 requests/s from one IP may
   get challenged; then the run shows 403s from Cloudflare, not from the app.

**Each run:**

```bash
# seed the test copy's database (runs inside the pod; scripts/ isn't in the image, so it's piped in)
kubectl --context homelab -n ruilingen-test exec -i deploy/ruilingen-test -- \
  python - --this-is-a-test-database --out - < scripts/seed_load.py > loadtest/users.json

# the token from your password manager, into this shell only (no echo, not in shell history)
read -rs "CF_ACCESS_CLIENT_ID?Client ID: " && export CF_ACCESS_CLIENT_ID; echo
read -rs "CF_ACCESS_CLIENT_SECRET?Client Secret: " && export CF_ACCESS_CLIENT_SECRET; echo

loadtest/.venv/bin/locust -f loadtest/locustfile.py --host https://test.ruilingen.app --headless --only-summary

kubectl --context homelab -n ruilingen-test exec -i deploy/ruilingen-test -- \
  python - --this-is-a-test-database --check < scripts/seed_load.py
```

(`read -rs "VAR?prompt"` is zsh; in bash use `read -rsp "prompt" VAR`.) The headers are sent
with every request and never printed. Revoke the token in Zero Trust when you're done testing.

## 3. Inside the cluster, as a Kubernetes Job

This leaves Cloudflare and your own connection out: the app pods and Postgres on the homelab, measured
from a pod next to it. `loadtest/k8s/job.yaml` runs Locust's official image in namespace
**ruilingen-test** against the Service `ruilingen-test`, preferably on another node than the
app. It is applied by hand, not via Flux, and deletes itself an hour after it finishes.

```bash
k() { kubectl --context homelab -n ruilingen-test "$@"; }   # zsh and bash

# 1. fresh load users + tokens in the test copy's database
k exec -i deploy/ruilingen-test -- \
  python - --this-is-a-test-database --out - < scripts/seed_load.py > loadtest/users.json

# 2. the script and the tokens for the Job (replace leftovers from an earlier run)
k delete job ruilingen-loadtest --ignore-not-found
k create configmap ruilingen-loadtest --from-file=loadtest/locustfile.py --dry-run=client -o yaml | k apply -f -
k create secret generic ruilingen-load-users --from-file=users.json=loadtest/users.json --dry-run=client -o yaml | k apply -f -

# 3. run it and read the summary (~3.5 minutes)
k apply -f loadtest/k8s/job.yaml
k wait --for=condition=complete --timeout=10m job/ruilingen-loadtest; k logs job/ruilingen-loadtest | tail -80

# 4. was the data still consistent? and how did the app pod do?
k exec -i deploy/ruilingen-test -- python - --this-is-a-test-database --check < scripts/seed_load.py
k top pod

# 5. clean up (or leave it: the Job goes by itself; the load users stay until the next seed)
k delete job ruilingen-loadtest --ignore-not-found
k delete configmap ruilingen-loadtest; k delete secret ruilingen-load-users
k exec -i deploy/ruilingen-test -- python - --this-is-a-test-database --remove < scripts/seed_load.py
```

Change the profile with the Job's `env` (`RAMP`, `HOLD`, and add `WAIT_MIN`/`WAIT_MAX`,
`PREFETCH` as needed). Inside the cluster the Job talks plain HTTP to the Service while the app
thinks it's `https://test.ruilingen.app`; the locustfile handles the resulting `Secure` session
cookie. The NetworkPolicy of `ruilingen-test` already lets pods of the same namespace in.
The app pod has a 512 Mi memory limit and no CPU limit; watch `kubectl top` during the run.

## 4. Roster drop: everyone posts in the same second

`loadtest/roster_drop.py` plays the evening a new roster comes out: everyone is logged in on
Plaatsen, all tap "Plaatsen" at the same instant, post five shifts each, and then scramble for
the same popular ones. Against the test copy, from inside the cluster:

```bash
loadtest/k8s/roster-drop.sh 60         # seeds, runs (~2.5 minutes), checks the data
loadtest/k8s/roster-drop.sh --remove   # afterwards: delete the load users and their shifts
```

Watch the live charts at http://localhost:8089, or keep Geven open on test.ruilingen.app (it
updates itself within a few seconds). Ctrl-C stops the load. The last lines compare: "posted: N shifts"
(what the colleagues saw succeed) and "roster drop: N shifts saved" (the database).

## Results

Local run on a MacBook (Apple silicon), Python 3.13, the app and Locust on the same machine,
database seeded with the defaults (≈ 160 open shifts on Geven at the start, ≈ 230 at the end).
0 failures in all runs, and `seed_load --check` reported "consistent" after each.

| Run (50 colleagues, 10 s ramp) | req/s | p50 | p95 | p99 | POST react p50 / p95 |
|---|---|---|---|---|---|
| fast: 1–4 s think time, prefetch on, 3 min | 25.7 | 1400 ms | 2400 ms | 3000 ms | 920 / 1800 ms |
| fast, prefetch off, 2 min | 23.0 | 25 ms | 1100 ms | 1700 ms | 6 / 370 ms |
| realistic: 5–15 s think time, prefetch on, 3 min | 24.0 | 19 ms | 220 ms | 440 ms | 6 / 29 ms |
| *with `BEGIN IMMEDIATE` and roster-release moments:* | | | | | |
| fast, prefetch on, 3 min | 25.7 | 1300 ms | 2300 ms | 3000 ms | 800 / 1700 ms |
| realistic, prefetch on, 3 min | 25.1 | 30 ms | 260 ms | 610 ms | 12 / 180 ms; roster posts 14 / 40 ms |

What this says:
- **Correct under load:** no 5xx (one fast run had one dropped connection, a test-client
  keep-alive artefact, now avoided), no failed request, every action ended in its expected message,
  and the data was consistent after every run. Racing reactions on rush shifts: all landed, one
  confirmation per shift.
- **The ceiling is ~25 requests/s** on this machine, whatever the mix. Below it (the realistic
  run) everything is fast; above it (the fast run asks for roughly 2–3× that) requests queue and
  every page takes 1–2 s. Nothing fails, it just gets slow.
- **The bottleneck is CPU in the one Python process, not SQLite.** Writes stay at 5–10 ms
  even under load (p50). A Geven page with ~160 shifts is ~250 kB of HTML and takes ~15–25 ms
  to render (Jinja: every card carries its own forms). app.js then prefetches three other tabs
  after every full page load, so one tap costs about four page renders: ~¾ of all requests.
- These numbers are from before the move to Postgres (one SQLite process). With Postgres there
  are two app pods, so the ceiling should roughly double; run it again (locally with one
  process for a like-for-like comparison, and in the cluster with both pods).
- The homelab nodes are likely slower per core than this laptop, so measure there (section 3)
  before drawing conclusions about the real thing. Ideas if it's too slow there: smaller cards
  (render the swap form only when opened), lighter prefetching, a smaller board.
