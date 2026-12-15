# Test copy (reference)

A second, throwaway Ruilingen at **https://test.ruilingen.app** for trying a change before it is
released. Same image and settings as production, but its own namespace (`ruilingen-test`), database,
secrets, and no mail. A banner on every page says "Testomgeving" (`ENVIRONMENT_LABEL`).

|  | production | test |
|---|---|---|
| URL | ruilingen.app | test.ruilingen.app (Cloudflare Access: allow list of emails) |
| Image | release tags `X.Y.Z` on `main` | every push to `dev` (`dev-<timestamp>-<sha>`) |
| Namespace / Secret | `ruilingen` / `ruilingen-app` | `ruilingen-test` / `ruilingen-test-app` |
| OpenBao | `ruilingen/app`, `ruilingen/db` | `ruilingen/test` (own `SESSION_SECRET`), `ruilingen/test-db` |
| Database | `ruilingen-db` (Postgres 16, 5Gi) | `ruilingen-test-db` (Postgres 16, 2Gi) |
| Backups | hourly `pg_dump` + Longhorn daily | none needed |
| Data | real | made up (`python -m app.cli demo-seed`) |

As with `deploy/homelab/`, these files are **only a reference copy**; the live ones go in
`cecedabro/homelab`.

## Files
- `apps/ruilingen-test/` namespace, Postgres (`postgres.yaml`, `externalsecret-db.yaml`), the
  app's ExternalSecret (builds `DATABASE_URL`), Deployment + Service + PodDisruptionBudget, the
  old SQLite PVC and the one-off `move-from-sqlite-job.yaml` (both only until the switch)
- `apps/network-policies/ruilingen-test.yaml` same ingress rules as production; the database only
  accepts the app pods and `ruilingen-db-client=true` jobs
- `apps/flux/ruilingen-test-image-policy.yaml` follow `dev` builds

## How the live copy differs from these files
The Homelab session set this up in `cecedabro/homelab`; three things there differ on purpose:
- **Image:** the live `apps/ruilingen-test/deployment.yaml` names a concrete tag
  (`ghcr.io/cecedabro/ruilingen-portaal:dev-<timestamp>-<sha>`), not `:dev`. Flux image automation
  rewrites that tag after every `dev` build (commits titled "Flux: update images"). Keep the
  `# {"$imagepolicy": "flux-system:ruilingen-test"}` marker on the line.
- **ImagePolicy:** it lives in `apps/flux/image-automation.yaml` next to production's policy, not
  in a file of its own. It reuses the ImageRepository `ruilingen` and picks the newest
  `^dev-(?P<ts>[0-9]{14})-[a-f0-9]+$` tag by timestamp.
  `apps/flux/ruilingen-test-image-policy.yaml` here is only the same policy shown on its own.
- **Backups:** the PVCs are the same as production's, but the Longhorn volumes behind them carry the label
  `recurring-job-group.longhorn.io/metrics=enabled` and not `.../default`. So it gets the weekly
  filesystem trim but not the `daily-backup` job (group `default`). That label is set on the
  Longhorn `Volume` object, not in git: a recreated PVC gets a new volume in the default
  group again, so label it again (or accept a backup of throwaway data).

## Setup (done in the homelab repo and Cloudflare)
1. OpenBao `ruilingen/test`: `SESSION_SECRET` (new random, never production's) and
   `PLANNING_EMAIL` (made up, e.g. `planning@voorbeeld.nl`); `ruilingen/test-db`:
   `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` (hex, so it fits in a URL).
2. Copy `apps/ruilingen-test/` and the network policy into the homelab repo; add the ImagePolicy
   to `apps/flux/image-automation.yaml` and let the existing ImageUpdateAutomation also update
   `apps/ruilingen-test/deployment.yaml`. Move the Longhorn volume out of the `default` group
   (see above).
3. Cloudflare tunnel: public hostname `test.ruilingen.app` → `http://ruilingen-test.ruilingen-test.svc:80`.
4. Cloudflare Access: an application for `test.ruilingen.app`, policy "allow: these emails"
   (starts with the owner's; the `/healthz` path may stay open for a status check).
5. First start: `kubectl -n ruilingen-test exec deploy/ruilingen-test -- python -m app.cli admin-link "Test Beheerder"`
   and `... demo-seed`.

## Giving a contributor access
1. **Cloudflare:** Zero Trust → Access → Applications → the `test.ruilingen.app` application →
   its Allow policy → add their email address under *Include → Emails*. They sign in at the site
   with a one-time code sent to that address. Remove the address again when they stop helping.
2. **The app:** send them a join link (colleague) or a login link for a beheerder account, from
   Beheer on the test copy or with
   `kubectl -n ruilingen-test exec deploy/ruilingen-test -- python -m app.cli join-link`
   / `... admin-link "Naam"`.
Never add an address to the production application for this: the test copy is the only place
contributors need.

## Using it
Merge a pull request into `dev`, wait ~5 minutes, try it on test. When it's good, release it:
merge `dev` into `main` and tag `main` (see [`../README.md`](../README.md#releasing)).
To start over: empty the database and let the app recreate the tables:
```bash
kubectl -n ruilingen-test exec ruilingen-test-db-0 -- sh -c \
  'psql -U "$POSTGRES_USER" "$POSTGRES_DB" -c "drop schema public cascade; create schema public;"'
kubectl -n ruilingen-test rollout restart deploy/ruilingen-test
```
Nothing on test matters.
