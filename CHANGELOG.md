# Changelog

Releases are deployed automatically when the `vX.Y.Z` tag is pushed (see
[deploy/README.md](deploy/README.md)). Every release lists these three, even when the answer is
"none", because they decide whether a deploy or rollback needs manual work:

- **Schema change**: migrations run at start and only go forward. If yes, a rollback also needs
  a database restore (the dump taken before the release, docs/runbook.md).
- **New secret keys**: must be in OpenBao `ruilingen/app` *before* the release, or the pod won't start.
- **Manifest changes**: must be made in the homelab repo (`apps/ruilingen/`) as well.

## 0.20.0 (merge the day before a new roster)

- **The boards are ordered per dagdeel**: headings like "Zaterdag avond", each with its own #1,
  #2, … Shifts already on the board get new numbers. A request for the whole day is listed under
  every dagdeel, with its place in each.

Schema change: none. New secret keys: none. Manifest changes: none.

## 0.19.0 (2026-12-30)

- **"Alle diensten"** is one button when you look for a shift (or say what you want back), shown
  as one label. R and Inwerk are ticked separately and otherwise mentioned as "behalve R en
  Inwerk".
- **Beheer** is an overview with a page each for Leden (with search), Uitnodigen, Planningmail,
  Soorten diensten and Zalen en tijden. A new login link shows inside that member's own line.
- **Beheerders edit the types of shift** (Soorten diensten): the ordinary ones, and the ones
  "Alle diensten" leaves out. Shifts already on the board keep their type; open posts for "alle
  diensten" follow the new list.
- **Profiel** is one page of lines that show their current setting and open in place. Mail about
  reactions has its own on/off button, so saving your name no longer touches it.
- **"Alle diensten" is a switch** in its own bar above the types; turning it on folds them away.
  It says what it leaves out ("behalve R en Inwerk") until you tick those.
- **Smoother deploys:** a page still open from before a release now loads the next page in full
  instead of putting it in the old styling, and the old release's files can no longer be cached
  under the new one's address.
- **One way of moving, everywhere:** what you tap reacts under your finger instead of flashing a
  grey box, choices fade to their colour, a page under another one (Beheer, Leden) slides in from the right
  and back out, and Profiel, Beheer and Help come up in place of what was there. "Reduce motion" on your phone leaves only the fades.
- **Help** is rebuilt: short steps per situation that open in place, and the login guide with
  pictures as a PDF (`scripts/login_guide.py` makes it).
- Beheer → Leden shows a check for a verified e-mail address. Profiel shows the themes as pictures.
- The demo data button is gone from Beheer; `python -m app.cli demo-remove` still does it.

Schema change: none. New secret keys: none. Manifest changes: none.

## 0.18.0 (2026-12-29)

- **Live boards:** Geven and Nemen update themselves while they're open. New shifts appear
  within about 5 seconds, taken ones disappear and reaction counts change, without moving what
  you're looking at. A shift you have open that's gone says so instead of vanishing.
- **Live notifications:** the bell checks every second. A new notification shows briefly above
  the tabs (× closes it), and Mijn and Meldingen update themselves while you're looking at them.
- The app keeps idle connections open for 100 seconds instead of 5, so a live check doesn't hit
  one that's just being closed.
- Load test for the evening a roster comes out (`loadtest/roster_drop.py`).
- The app's memory goes from 256Mi to 512Mi (limit) and 96Mi to 192Mi (request): 60 people at
  once took up to 289Mi.

Schema change: none (rolling back needs no database restore). New secret keys: none. Manifest
changes: **yes**, the memory in `deployment.yaml` (already done in homelab).

## 0.17.4 (2026-12-29)

- **Fix: the app could lock up when very many requests came in at once.** Requests held every
  database connection while waiting for a thread, and every thread waited for a connection: 30
  seconds of nothing, errors, and a restarted pod (load test with 120 people). Now no more
  requests are handled at once than there are connections; the rest wait a moment.

Schema change: none. New secret keys: none. Manifest changes: none.

## 0.17.3 (2026-12-27)

- **Beheer → Leden** shows per member "e-mail ingesteld" or "geen e-mail", never the address:
  the database only answers yes or no.
- Profiel shows your address shortened (`d•••@v•••.nl`), so an admin who opens a member's login
  link can't read it there. Mail errors in the logs no longer contain the address.
- A used or expired login link says it works once and how to get a new one; Beheer warns not to
  open someone's login link yourself; the login-mail message says what to do when no mail comes.

Schema change: none. New secret keys: none. Manifest changes: none.

## 0.17.2 (2026-12-27)

- **Back into your account:** joining with a name that already exists now explains that you have
  an account but aren't logged in in this browser, and links to `/login`. There, someone with a
  confirmed address can have a login link mailed. The page never says whether an address is known.
- Submitting an old join page while already logged in goes to the boards instead of "naam is al
  in gebruik".

Schema change: none. New secret keys: none. Manifest changes: none.

## 0.17.1 (2026-12-20)

- **Testmail sturen**: Profiel → E-mail has a button that sends a mail to your own address right
  away and says whether the mail server accepted it (or that it failed). At most 3 per person per
  10 minutes, counted in `login_failures` so both pods agree.

Schema change: none. New secret keys: none. Manifest changes: none.

## 0.17.0 (2026-12-20)
- **Stricter move check:** after copying, `migrate-from-sqlite` now compares every value of every
  row (by primary key, after the same conversion), not just the row counts, so a wrong
  conversion can't pass as "klopt". It ends with `klopt: elke tabel en elke waarde is gelijk`.
- **Waiting for the database at start:** a new pod is refused by the database for a few seconds
  while the network policy catches up. The entrypoint and the move Job now first run
  `python -m app.cli wait-for-db 60`, instead of failing and restarting once.
- **Retries under a crowd:** `run_write` now keeps retrying a cancelled change for up to 8 seconds
  with growing random waits, instead of 10 quick tries. With 50 colleagues posting at the same
  second, a slower server could run out of tries and show an error page.
- Schema change: **yes, the database moves from SQLite to Postgres.** The data is copied once
  with `migrate-from-sqlite` (deploy/README.md, "Switching to Postgres"). Rollback: the previous
  image on the untouched SQLite volume, the same day; anything entered on Postgres is lost.
- New secret keys: **yes.** OpenBao `secret/ruilingen/db` (`POSTGRES_DB`, `POSTGRES_USER`,
  `POSTGRES_PASSWORD`, hex) must exist before the release; `DATABASE_URL` in `ruilingen-app` is
  built from it by the ExternalSecret. Test: `secret/ruilingen/test-db`.
- Manifest changes: **yes.** New `ruilingen-db` StatefulSet + Service + ExternalSecret and a
  database NetworkPolicy; the app's ExternalSecret builds `DATABASE_URL`; the Deployment goes to
  2 replicas with RollingUpdate and a PodDisruptionBudget, without `/data`; a one-off
  `move-from-sqlite-job.yaml`. Reference copies in `deploy/homelab/` and `deploy/homelab-test/`.
- **App icon:** new, cleaner swap arrows, teal by default (was maroon). Under Voorkeuren a
  colleague can choose **App-icoon**: teal, rood or roze, per device (cookie `icon`). The browser
  tab, the apple-touch-icon and the manifest follow it; the test copy stays amber (brighter now).
  An app already on the home screen keeps its old icon (iPhone copies it when you add it, Android
  rarely updates it): remove it and add it again. The hint in Profiel says so. (This change itself
  has no schema change, no new secret keys and no Kubernetes manifest changes.)
- **Postgres and two app pods:** Ruilingen now stores its data in Postgres 16 instead of a SQLite
  file, and runs as two pods that are replaced one at a time, so a release no longer takes the
  app down for a moment. For colleagues nothing changes. Under the hood:
  - every change runs SERIALIZABLE and is run again when Postgres cancels it for overlapping
    with another one (`run_write`), the same guarantee `BEGIN IMMEDIATE` gave on SQLite;
  - joining with a name someone takes at the same moment, renaming yourself and making someone
    beheerder go through `run_write`; names are unique in the database too (ignoring capitals);
    a login link tapped on two devices at once logs in only once;
  - migrations and the cleanup loop take a Postgres advisory lock, so only one pod does them;
  - failed login/join attempts are counted in a table (`login_failures`), shared by both pods;
  - the app's own hourly SQLite copies are gone: Homelab's hourly `pg_dump` and the nightly
    Longhorn backup replace them (restore: docs/runbook.md);
  - the SQLite migrations moved to `migrations/sqlite-archive/`; one Postgres baseline replaces them;
  - `migrate-from-sqlite` reads a private copy of the SQLite file (and its `-wal`), so it works on
    the read-only volume in the move Job; that Job's `/tmp` is 2Gi.
- **Docker Compose:** `docker compose up -d db` gives developers the same Postgres locally (the
  tests use its `ruilingen_test` database); `docker compose up --build` runs the whole app.
- **Plaatsen:** required fields have a red star. Above the button a line says live what's still
  missing ("Nog nodig: datum, begintijd"), and the button is greyed out until it's complete.
  Tapping it early jumps to the first missing field and turns the line red. Without JavaScript
  the server's message works as before.
- **Board order:** within a day, Geven and Nemen now list shifts by who posted first (so #1, #2,
  #3 read in order) instead of by start time. "Volgorde" in the filter has "Op starttijd" for the
  old order.
- **Time filter:** the filter on Geven and Nemen has a "Vanaf" time (e.g. 17:00): only shifts
  that start at or after it. A bare dagdeel counts from its usual start; a request without any
  time stays visible.
- **Undo for Weghalen:** after taking down your own shift, Mijn shows "Ongedaan maken" for 10
  minutes. The shift comes back in its old place in the posting order, and the reactions that were
  waiting come back as pending (those people get a notification). Not offered for shifts a
  beheerder removed or that were used in a swap.
- **No sideways jump:** on desktop the page no longer shifts about 7px when a page is long enough
  for a scrollbar (the space for it is always reserved).
- **Test favicon:** the test copy has an amber icon (same colour as its banner), so its tab
  can't be mistaken for the live app.
- **Cards:** a bit more space between the "ruil" label and the shift-type pill.
- **Load test (developers only, not in the image):** `tests/test_concurrency.py` races many
  colleagues on the same shift in CI (one winner, clean Dutch messages, no 500s, no duplicates).
  `scripts/seed_load.py` makes made-up "Load NN" users with login tokens on a local or test
  database only (refuses the live app), and `loadtest/` has a Locust script, a one-off Kubernetes
  Job for the test namespace and how to run it locally, through Cloudflare or in the cluster.
- **Race fixed:** a reaction sent in the same instant that the owner confirmed someone else
  could stay "wacht op …" forever on a shift that was already given away (and the owner got a
  notification for it). A change's checks and writes now always see the same data (SERIALIZABLE
  in `run_write`, see "Postgres and two app pods" above), so they can't interleave.

## 0.16.0 (2026-12-15)
- **Test copy:** optional `ENVIRONMENT_LABEL` setting shows a banner on every page (empty = none).
  Reference manifests for a separate test deployment are in `deploy/homelab-test/`.
- **Guessing is slowed down:** after 10 failed tries in 10 minutes from one IP, `/join/<code>` and
  `/login/<token>` answer "Te veel pogingen" (failures only, in memory; a taken name doesn't count).
- **Style guide:** `docs/styleguide.html` shows every component in light, dark and roze side by
  side, using the real stylesheet. All colours now come from tokens (a few were hardcoded), radio
  buttons use the theme colour, and a lost Beheer spacing rule is back. A test keeps the
  stylesheet, the templates and the style guide in step.
- **Smoother:** the tab marker slides to the new tab, the Geven/Nemen switch has a sliding
  thumb, fields that appear fade in, panels (filter, shift cards) slide open where the browser
  can (Chrome; Safari fades the contents in), chips and buttons change colour softly, and the
  theme button cross-fades. Nothing moves for people who turned on "reduce motion".
- **Roze:** soft pink header and a pink heart. Profiel says "Ruilingen in "Mijn diensten" tonen"
  and explains that a swap stays until someone taps Verstuurd.
- **dev and main:** pull requests now go to `dev`, which deploys to test.ruilingen.app
  automatically. `main` is what's live: a release merges `dev` into `main`, and a `vX.Y.Z` tag on
  `main` deploys production (CI refuses tags elsewhere). Library versions are pinned in
  `requirements.lock`, so production gets exactly what test ran. Release and hotfix steps are in
  `deploy/README.md`.
- **Docs for newcomers:** README and CONTRIBUTING rewritten: run it locally step by step, a first
  tour, where things go, styling rules, and the day-to-day git workflow (branch → pull request into
  `dev` → test copy → release), with fixes for common git mix-ups. Pull requests get a template.
- **Release process:** the first release made the new way (release pull request `dev` → `main`,
  then the tag). Production's manifests are unchanged; only the test copy follows `dev`.
- Schema change: none
- New secret keys: none
- Manifest changes: none
- **Home-screen app:** Ruilingen can be added to the home screen as its own app (own window, name
  and icon): web manifest at `/manifest.webmanifest`, PNG icons, apple-touch-icon, theme colour per
  theme (the address bar follows the header). The test copy installs as "Ruilingen test" with the
  amber icon. Deliberately no service worker: every release still arrives at once, nothing works
  offline. Help has a short "Op je beginscherm" block (iPhone: log in in Safari first). "Manifest
  changes: none" above means the Kubernetes manifests, not this web manifest.

## 0.15.1 (2026-12-14)
- **Beheer, Zalen en werkplekken:** clearer and in the theme colour: a short explanation of what it is
  for, labelled steps (Zalen, Werkplekken voor alle zalen, Standaardtijden), tinted pills.
- **Roze thema** is colours and shapes only now: the tab bar sits where it does in the light theme.
  The header button now cycles moon (dark) → sun (roze) → heart (light) → moon.
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.15.0 (2026-12-14)
- **Zalen and werkplekken as pills:** Beheer has one card, "Zalen en werkplekken". Each zaal is a
  block with its werkplekken as pills: tap one to rename it, × to remove it, type in the dashed
  pill and press Enter to add one; "+ Zaal" adds a zaal. One **Opslaan** for everything. Renaming
  a zaal now keeps its werkplekken (the old text boxes lost that link). Without JavaScript the
  pills are plain text fields (empty = removed).
- **Dagdeel times** are three rows with time pickers instead of a text box.
- **Invites:** "Oude links wissen" removes revoked, expired and used-up invite links from the
  list (the group link and working links stay).
- **Roze thema ("Zijde"):** a third theme next to light and dark, chosen in Profiel (per device):
  ivory white, soft shadows instead of borders, round shapes and a floating tab bar. No green:
  Bevestigen is white with a pink edge.
- The routes `/beheer/lijsten` and `/beheer/werkplekken` are replaced by `/beheer/zalen`.
- **After a test round:**
  - Mijn lists a swap that still needs its mail to planning first, then open shifts, then
    swaps that were already mailed.
  - The bell no longer keeps "X wil je dienst overnemen" once that reaction is withdrawn,
    declined, expired or confirmed (and re-reacting no longer doubles it). "Afgewezen" names the
    shift.
  - Uitloggen asks first and says you'll need a new link.
  - Making an invite, a login link or a device link now redirects, so reloading no longer makes a
    second one (the link is shown once).
  - The moon button in the header returns to the theme you left (roze or light), roze radios are
    pink, Plaatsen no longer keeps an old error banner when you switch Geven/Nemen, and a
    missing field gives the app's Dutch message instead of the browser's.
  - Wording: "Account" is "Profiel" everywhere; Help tells you to ask in the group chat who the
    beheerder is; clearer hint under "In elke zaal"; a Soort label on "Wat wil je terug?".
  - Beheer's inline style (blocked by our own CSP) is a CSS class now.
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.14.1 (2026-11-16)
- **Backup before a schema change:** at container start, before migrations run, the app now
  copies the database to `/data/backups/ruilingen-…-voor-migratie.db` when the release changes
  the schema (skipped otherwise, and at most once per 15 minutes so a restarting pod can't push
  out the hourly copies). In 0.13–0.14.0 the start-up copy was made *after* migrating.
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.14.0 (2026-11-16)
- **Old things go by themselves:** a shift leaves Geven/Nemen as soon as it starts (not at the
  end of the day). A completed swap leaves Mijn after the shift, once planning has been mailed;
  until then it stays. **Wissen** clears a swap from your own Mijn sooner.
- **Notifications:** clear one (×) or all (**Alles wissen**). Notifications about a shift day
  that's over go automatically, read ones after a week (adjustable).
- **Profiel:** the account page is now Profiel (footer link), with preferences: how long
  completed swaps and read notifications stay, which tab the app opens on, light/dark.
- **Help:** a public `/help` page explaining the app, linked in the footer; new users see a
  one-time "Nieuw hier?" banner.
- **Past midnight:** an end time before the begin time is a shift that runs into the next day,
  shown as `+1`; the post form says so as you type. More than 12 hours is refused as a typo
  (16:12 – 15:12).
- Schema change: **yes** (user preference columns, `notifications.about_date`, new table
  `hidden_deals`). A rollback needs restoring the backup from before this release
  (`/data/backups`, see docs/runbook.md).
- New secret keys: none
- Manifest changes: none

## 0.13.0 (2026-11-15)
- **Hourly backups:** the app copies the database every hour (and at every start) to
  `/data/backups`, keeping the last 48. `python -m app.cli backup` makes an extra copy,
  `backups` lists them. Settings: `BACKUP_EVERY_MINUTES`, `BACKUP_KEEP`, `BACKUP_DIR` (optional).
- **Uptime check:** a GitHub Actions workflow checks `/healthz` from outside every 15 minutes.
- **Runbook:** docs/runbook.md (outage, bad release, restoring a backup, messages to colleagues).
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.12.2 (2026-11-05)
- **Fix:** Beheer showed the werkplekken without their zaal, so saving again wiped the link
  between werkplek and zaal. Werkplekken are now edited in one box per zaal (plus one for every
  zaal), and saving the page again keeps everything.
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.12.1 (2026-11-05)
- **Werkplek follows zaal:** a werkplek can be tied to zalen on Beheer (`Bachfoyer | Grote Zaal`);
  the werkplek list then only shows the ones that fit the chosen zaal.
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.12.0 (2026-11-05)
- **Geven / Nemen:** the two boards are now called Geven and Nemen (tab bar, post form).
- **Dagdeel on Geven:** pick ochtend/middag/avond and the begin/eind times are filled in (editable);
  the typical times are an admin setting on Beheer.
- Schema change: none
- New secret keys: none
- Manifest changes: none

## 0.11.1 (2026-10-31)
- Security update of the web libraries, fixing published advisories (mostly denial-of-service
  through crafted requests): FastAPI 0.115.12 → 0.162.0, Starlette 0.46.2 → 1.10.0 (now pinned
  explicitly, as the app imports it), python-multipart 0.0.20 → 0.0.32. Dev only: pytest 9.2.0.
- No functional changes.

- Schema change: none (rollback = pin the previous image tag)
- New secret keys: none
- Manifest changes: none

## 0.11.0 (2026-10-15)
- MIT license added (LICENSE).
- Account → E-mail redesigned: shows your current address, "Wijzig adres" opens a field (the
  old button silently re-sent a confirmation for the same address and looked like it did nothing),
  "Verwijder e-mailadres" deletes it from the database together with any unconfirmed attempt, and an
  address waiting for confirmation is shown. Re-entering the same address is refused.
- Fix: duplicate HTML id on the account page.

- Schema change: none (rolling back is just pinning the previous image tag)
- New secret keys: none
- Manifest changes: none

## 0.10.0 (2026-10-15)
- Posting order (#1, #2, …) is now counted per day: among the shifts for the same date.
- "Ik heb er een" / "Ruil voorstellen" buttons show the pointer cursor on desktop (they showed
  a text cursor).
- On a wanted request, "Mijn aangeboden dienst" only lists your offers of that same day (also
  enforced on the server). A swap offer still accepts a shift of any day.
- Last login is no longer recorded: the column is dropped and Beheer no longer shows it.
- Docs: the database as an ERD (docs/erd.md) and complete SQL (docs/schema.sql), generated from
  the models by `python -m scripts.dump_schema`; a test keeps them up to date.

- **Schema change: yes** (`6e7157523f57`: drops `users.last_login_at`; data-destroying by design).
  Rolling back to 0.9.0 needs a database restore (the column would come back empty).
- New secret keys: none
- Manifest changes: none

## 0.9.0 (2026-10-15)
- Swaps (ruilen): when giving a shift away you choose Weggeven, Ruilen or Allebei, and can say
  what you'd like back (date range, types; optional). Others propose a swap with "Ruil
  voorstellen": type in the shift they give back, or pick one of their own offered shifts
  (which is taken down when the swap is confirmed). Proposals outside the wish are allowed
  and get a "buiten je wens" note. The orange "ruil" / "ruil of weg" label shows it on the board.
- Completed swaps show both shifts on Mijn, and the email to planning lists both (own,
  admin-editable template for swaps).
- The "vandaag/morgen" label is gone from the shift cards.
- The demo data now includes swap offers and proposals.

- **Schema change: yes** (`aeb3cc50550f`: `listings.mode/want_from/want_to/want_types`,
  `reactions.offer_date/offer_listing_id`; existing rows become "give" and earlier replies get
  their date). Rolling back to 0.8.0 needs a database restore.
- New secret keys: none
- Manifest changes: none

## 0.8.0 (2026-10-14)
- New compact shift cards: day first (bold), start–end time smaller next to it, type on the
  right; #rank, name, vandaag/morgen and reaction status on the second line. Tap a card to
  open zaal/werkplek/opmerking and the actions. On Mijn, shifts that need you open by
  themselves.
- Notification mail only for "someone reacted to your shift" (one on/off switch on Account);
  clearer mail text with a direct link. Everything else stays in the bell.
- Demo data for the pilot: made-up colleagues and shifts (`python -m app.cli demo-seed`),
  removable with one button on Beheer ("Demo-data verwijderen") or `demo-remove`.
- deploy/README.md: step-by-step mail setup.

- Schema change: none. Rollback = pin the previous image tag.
- New secret keys: none (mail stays off until SMTP_USERNAME/SMTP_PASSWORD are added).
- Manifest changes: none

## 0.7.0 (2026-10-14)
- Date shown inside every shift card (calendar tile) with the time next to it, plus
  "vandaag"/"morgen"; no more separate day headings. Overall styling pass: white cards on a
  soft background, aligned zaal/werkplek/opmerking, consistent spacing, quieter admin links.
- The planning email template is editable by admins on Beheer (placeholders like `{gever}`,
  `{nemer}`, `{details}`; "Standaard terugzetten" restores the default). "Mail naar planning"
  opens it in your own mail app.
- Code restructured: `app/services/` (rules per area) and `app/web/` (session, rendering,
  routes per area); tests split per area. New docs: docs/architecture.md, docs/database.md,
  CONTRIBUTING.md; the original brief moved to docs/brief.md.
- Repository: CODEOWNERS; `main` and release tags protected (only the owner merges and tags).

- Schema change: none (the template is stored in the existing `app_settings` table).
  Rollback = pin the previous image tag.
- New secret keys: none
- Manifest changes: none

## 0.6.0 (2026-10-14)
- Invite links: the main group-chat link (the existing one keeps working) plus extra links
  admins create with an optional expiry and use limit, revocable; admin invite links are always
  single-use and valid 24 hours. Beheer shows how often each link was used.
- Members on Beheer: promote/demote, one-time login link, delete (account and all its data;
  people who reacted to their open shifts are notified). "Block" is gone.
- Admins can delete any open offer or request; the poster and reactors are notified.
- The last admin can't be demoted or deleted.
- No more email login (and no `ADMIN_EMAILS` bootstrap): joining is only through invite links.
  Email stays optional, verified, and only for notifications; verifying doesn't log in.

- **Schema change: yes** (`7e500a3621ae`: new `invite_links` table; the group link's code moves
  from `app_settings` into it). Rolling back to 0.5.0 needs a database restore.
- New secret keys: none (`ADMIN_EMAILS` is no longer read)
- Manifest changes: none

## 0.5.0 (2026-10-14)
- Instant navigation: the four tabs are prefetched and links swap the page in place (no
  reload); full page loads cross-fade (view transitions). Weggeven/Zoeken switches in place.
- Clearer active tab in the bottom bar (tinted pill, bold label, indicator).
- Offers (and shifts offered in reply) require type, date, begin and end time.
- Zaal and werkplek are fixed choices from lists admins edit on Beheer (stored in the database,
  not in this public repo; generic defaults until set).
- Shift type "I" is now "Inwerk".
- iOS Safari: date/time inputs no longer overflow on narrow screens.

- **Schema change: data only** (`410c76a25636` renames shift type `I` → `Inwerk` in existing
  rows). Rolling back to 0.4.0 needs a database restore (0.4.0 doesn't know "Inwerk").
- New secret keys: none
- Manifest changes: none. After deploy, set the real lists once on Beheer (or
  `python -m app.cli set-list halls "...;..."`).

## 0.4.0 (2026-10-13)
- Light/dark switch in the header, remembered per device (cookie); light stays the default.
- Posting time removed from the boards (the #n posting order stays).
- "Wanneer" filter is now a week calendar (monday–sunday) with selectable days, from today up
  to the end of the latest published rooster (published tuesdays for the week after), or the
  furthest posted shift if later. Each day shows how many shifts it has.

- Schema change: none (rollback = just pin the previous image tag)
- New secret keys: none
- Manifest changes: none. Optional env `ROSTER_RELEASE_WEEKDAY` (default 1 = tuesday).

## 0.3.0 (2026-10-13)
- Shifts: only date + type required; optional time or dagdeel, zaal, werkplek, opmerking.
- Shift type shown as a single label; bottom tab bar on phones; light theme only for now.
- New look: navy header, teal accent, boards grouped by date with the time on the left,
  zaal/werkplek/opmerking written out.
- Filters: soort, deze/volgende week, dagdeel, zaal, nog vrij / al gereageerd.
- Posting order stays visible: every shift shows #n (who posted first, over the whole board),
  and "Volgorde: Eerst geplaatst" lists the board oldest-posting first.
- Shifts someone already reacted to show "1 reactie · wacht op …"; others can still react
  as backup ("Reageer als 2e") and see their place in line.

- **Schema change: yes** (`73538935c3ff`: adds `listings.daypart/hall/workplace`,
  `reactions.offer_daypart/offer_hall/offer_workplace`; add-column only). Rolling back to 0.2.0
  needs a database restore.
- New secret keys: none
- Manifest changes: none

## 0.2.0 (2026-10-13)
- Join via a group link with just a name (`/join/<code>`); email optional and verified.
- One-time links for other devices (Account) and for colleagues who lost access (Beheer).
- `python -m app.cli admin-link "Name"` / `join-link` for the server shell.
- Leaner UI: no custom fonts, no HTMX, no explanations; gzip; immutable static caching.
- Mail optional: `MAIL_BACKEND=none` hides email features.
- Fix: migrations were not committed once the SQLite foreign-key pragma was set.

- **Schema change: yes** (`7308e71681ff`: `users.email` nullable, `login_tokens.email`, `app_settings`).
  Rolling back to 0.1.0 needs a database restore.
- New secret keys: none (`SMTP_*`, `ADMIN_EMAILS` became optional).
- Manifest changes: `MAIL_BACKEND=none`, SMTP env vars commented out.

## 0.1.0 (2026-10-13)
First release: boards, first-come reactions, confirm, planning email, magic-link login.

- Schema change: initial schema (`d2df602710cd`).
- New secret keys: `SESSION_SECRET`, `PLANNING_EMAIL` (+ `SMTP_*`, `ADMIN_EMAILS` for mail).
- Manifest changes: initial manifests.
