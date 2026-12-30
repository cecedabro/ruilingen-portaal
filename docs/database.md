# Database

One Postgres 16 database: the `ruilingen-db` pod in the cluster (Longhorn volume; backups in
[runbook.md](runbook.md)), `docker compose up -d db` locally. Tables are defined in [`app/models.py`](../app/models.py) and
changed only through Alembic migrations (see [architecture.md](architecture.md#data-changes-and-migrations)).

**At a glance:** the diagram is in [erd.md](erd.md) and the complete SQL in
[schema.sql](schema.sql). Both are generated from `app/models.py` (`python -m scripts.dump_schema`)
and a test fails when they're out of date, so they always match the code. This page explains
what each table and column is for.

Conventions:
- Timestamps are `timestamptz` in UTC (`UTCDateTime`) and shown in Europe/Amsterdam.
- Shift times are `"HH:MM"` strings; an end before the start means past midnight.
- Statuses are short strings. The allowed values are the `StrEnum`s in `models.py`.
- Deleting a user cascades (`ON DELETE CASCADE`) to everything they own.

## Tables

```mermaid
erDiagram
    users ||--o{ listings : posts
    users ||--o{ reactions : makes
    users ||--o{ notifications : receives
    users ||--o{ hidden_deals : hides
    users ||--o{ login_tokens : has
    users |o--o{ invite_links : created_by
    users |o--o{ listings : mail_sent_by
    listings ||--o{ reactions : gets
    listings ||--o{ hidden_deals : "hidden in"
    app_settings {
        text key
        text value
    }
```

`app_settings` is key/value with no relations; so is `login_failures` (below).

Full column-level diagram: [erd.md](erd.md).

### `users`: a colleague

| Column | Notes |
|---|---|
| `id` | |
| `name` | shown to everyone; unique ignoring capitals (index `uq_users_name_lower` on `lower(name)`; `services/members.py` gives the friendly message) |
| `email` | optional, only for notification mails; set after verification; unique |
| `email_notifications` | mails on/off (only matters with an email) |
| `is_admin` | can use Beheer |
| `is_active` | inactive users can't log in |
| `session_epoch` | bumped by "log out everywhere"; cookies with an older value stop working |
| `created_at` | when the account was made (we don't record logins) |
| `keep_deals_days` | Profiel: days a completed swap stays in Mijn after its shift ended (0 default, 7, empty = until housekeeping); always shown while planning isn't mailed |
| `keep_read_days` | Profiel: days before read notifications are deleted (1, 7 default, empty = until housekeeping) |
| `start_page` | Profiel: where `/` lands: `aangeboden` (Geven), `gezocht` (Nemen) or `mijn` |
| `help_seen` | false until the "Nieuw hier?" banner was opened or closed |

### `listings`: a shift on a board

| Column | Notes |
|---|---|
| `kind` | `offer` (Aangeboden: given away) or `wanted` (Gezocht: looked for) |
| `user_id` | who posted it |
| `date` | the shift date |
| `shift_type` | offer: one type, e.g. `HG` or `Inwerk` |
| `mode` | offer: `give` (anyone can take it), `trade` (swap only: a reaction must carry a shift back) or `both` |
| `want_from`, `want_to`, `want_types` | offer with a swap: what the poster would like back (all optional; a hint only, proposals outside it are allowed) |
| `wanted_types` | wanted: acceptable types, comma separated (`H,HG,G`) |
| `start`, `end` | offer: required `HH:MM` |
| `daypart` | wanted: `ochtend` / `middag` / `avond`, empty = the whole day |
| `hall`, `workplace` | offer: optional, chosen from the admin lists |
| `note` | "opmerking", max 200 characters |
| `status` | `open` → `taken` (owner confirmed a reaction) or `removed` |
| `created_at` | posting time: decides the #1, #2 posting rank among the shifts of the same day and dagdeel |
| `closed_at` | when it became taken/removed |
| `mail_sent_at`, `mail_sent_by_id` | someone said "Verstuurd" for the planning mail |

### `reactions`: someone responding to a listing

| Column | Notes |
|---|---|
| `listing_id`, `user_id` | |
| `status` | `pending` → `accepted` / `declined` / `withdrawn` / `expired` |
| `offer_type`, `offer_date`, `offer_start`, `offer_end`, `offer_hall`, `offer_workplace` | the shift the reactor gives back: in reply to a wanted request, or in a swap proposal on an offer |
| `offer_listing_id` | set when the reactor picked one of their own open offers for this; that offer is removed when the swap is confirmed |
| `offer_daypart` | legacy (0.3–0.4), no longer written |
| `created_at` | decides "who was first" (with `id` as tie-breaker) |
| `decided_at` | when the status left `pending` |

Index `uq_reaction_pending`: unique `(listing_id, user_id)` **where** `status = 'pending'`:
one open reaction per person per listing, enforced by the database itself.

Listing status:

```mermaid
stateDiagram-v2
    direction LR
    [*] --> open
    open --> taken: owner confirms a reaction
    open --> removed: owner or admin removes it
```

Reaction status:

```mermaid
stateDiagram-v2
    direction LR
    [*] --> pending
    pending --> accepted: owner chose this one, listing becomes taken
    pending --> declined: owner said no
    pending --> withdrawn: reactor took it back
    pending --> expired: another one chosen or listing removed
```

A **completed swap** is a `taken` listing plus its `accepted` reaction. Who gives and who
takes depends on the kind (`services/listings.py:Deal`): on an offer the poster gives the
shift away; on a wanted listing the reactor gives theirs. On an offer where the accepted
reaction carries a shift back (a real swap, "ruil"), `Deal.return_shift` is what the reactor
gives to the poster, and the email to planning lists both.

### `notifications`: the bell

`user_id`, `text`, `link` (where tapping it goes), `created_at`, `read_at` (set when
`/meldingen` is opened), `about_date` (the last shift day it's about; empty on older rows). The
user can delete them one by one or all at once.

### `hidden_deals`: swaps cleared from Mijn

`user_id`, `listing_id`: a completed swap that this user cleared ("Wissen"). Only hides it for
them; goes when the listing is deleted.

### `login_tokens`: one-time links

`user_id`, `token_hash` (SHA-256 of the token; the token itself is never stored),
`expires_at`, `used_at`, and `email`: when set, the token verifies that address instead of
logging in.

### `invite_links`: ways to join

| Column | Notes |
|---|---|
| `code` | the random part of `/join/<code>` |
| `label` | a name for admins ("Groepsapp", "nieuwe lichting") |
| `role` | `member` or `admin` (admin links: always 1 use, 24 hours) |
| `is_main` | the group-chat link (exactly one non-revoked) |
| `max_uses`, `uses` | limit (empty = unlimited) and how many joined through it |
| `expires_at`, `revoked_at` | empty = never expires / still active |
| `created_by_id`, `created_at` | |

### `login_failures`: guessing attempts

One row per failed invite-code or login-link attempt (`bucket` `join` or `login`; `ip` is the
real client IP) and `at`. Ten in ten minutes from one address and `services/ratelimit.py` says
"Te veel pogingen". Two buckets count every request instead of failures: `loginmail` (a login
link by mail, 20 per IP) and `testmail` (3 per person, with `user:<id>` in `ip`). In a table rather than in memory, so both app pods count the same attempts;
housekeeping deletes rows older than ten minutes.

### `app_settings`: runtime settings

Key/value rows that admins change on Beheer, so employer-specific text stays out of this
public repository:

| Key | Value |
|---|---|
| `halls` | zaal choices, one per line |
| `workplaces` | werkplek choices, one per line; a line may end in `\| Zaal, Zaal` to offer it only for those zalen |
| `mail_subject`, `mail_body` | the planning mail template for a shift given away (absent = the default in `services/planning.py`) |
| `mail_trade_subject`, `mail_trade_body` | the same for a real swap (two shifts) |
| `daypart_times` | typical begin–end per dagdeel for the post form, lines like `avond 18:00-23:00` (absent = defaults in `services/appdata.py`) |
| `shift_types` | the types of shift to choose from, one per line; `R \| apart` is one that "alle diensten" leaves out (absent = `DEFAULT_TYPES` in `app/shifts.py`; `services/shift_types.py`) |
| `demo_user_ids` | ids of the made-up demo colleagues (`services/demo.py`), so they can be removed in one go |

## Retention

Shifts leave Geven/Nemen (and Mijn, while still open) as soon as they start, local time; a shift
whose end is before its start runs past midnight (max 12 hours). That's a filter, not a delete.

`services/housekeeping.py` runs every 6 hours and deletes:
- listings whose date is more than `RETENTION_DAYS` (default 42) ago, with their reactions;
- removed listings closed more than `RETENTION_DAYS` ago;
- notifications older than `RETENTION_DAYS`, about a shift day that's over, or read longer
  ago than the user's `keep_read_days` (opening `/meldingen` applies the same rules at once);
- login tokens that expired more than a day ago;
- guessing attempts (`login_failures`) older than ten minutes.

Both app pods run the cleanup loop; a Postgres advisory lock makes sure only one of them works
at a time (the other skips that round).

## Looking at the live data

`psql` in the database pod (read-only by habit: these are real colleagues):

```bash
kubectl -n ruilingen exec -it ruilingen-db-0 -- sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"'
# then e.g.  select count(*) from users;
```

For real changes, make a dump first ([runbook.md](runbook.md), "Before something risky").
