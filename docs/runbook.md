# Runbook: when something goes wrong

Calm first: Ruilingen being down means colleagues swap the old way for a while. Nobody misses a
shift because of it. The one thing worth protecting is the data, and that has three layers:

| Layer | How often | Kept | Where | Covers |
|---|---|---|---|---|
| `pg_dump` (Homelab's CronJob) | hourly | see homelab `apps/ruilingen/` | homelab backup volume | bugs, mistakes |
| Longhorn backup of `ruilingen-db` | nightly 02:00 | 7 | NAS | volume / node loss |
| Off-site copy | nightly 05:00 | | Backblaze B2 (encrypted) | house / NAS loss |

Commands below assume `kubectl --context homelab`. The database pod is `ruilingen-db-0`; inside
it, `$POSTGRES_USER` and `$POSTGRES_DB` are set.

## 1. "The site is down" (uptime alert, or colleagues tell you)

1. Post the fallback message (below) so nobody waits on you.
2. `curl -sS https://ruilingen.app/healthz`. A Cloudflare error page means the tunnel or the
   house is down; a slow or 5xx answer means the app.
3. `kubectl -n ruilingen get pods` and `kubectl -n ruilingen logs deploy/ruilingen --tail=100`.
4. Just released? Go to 2. Cluster/house down and not coming back today? See the emergency plan
   (not built yet). Otherwise fix it when you can: a few hours down is fine.

## 2. A release broke something

Roll forward to the old code as a hotfix: a branch from `main` with `git revert <commit>` and a
CHANGELOG entry, a pull request into `main`, then tag a new patch version (`vX.Y.Z+1`) on `main`.
Flux deploys it like any release. Afterwards bring `main` back into `dev` (see
[deploy/README.md](../deploy/README.md#hotfix)). Don't move or delete existing tags.

If the broken release had a **schema change**, the old code may not run on the new schema:
restore the dump taken just before the release (section 3, then release the revert). Writes
since the release are lost; the hourly dumps and the Longhorn backup are the fallback.

## 3. Data got damaged (bug, wrong click)

Dumps are `pg_dump -Fc` files: one file per hour, restored with `pg_restore`. They contain real
colleagues: keep a copy you download off shared places and delete it when you're done.

1. Pick the last good hour (times are Europe/Amsterdam) from Homelab's backup volume
   (`apps/ruilingen/` in the homelab repo says where the CronJob writes), and copy that file to
   your computer as `restore.dump`.
2. Stop the app. Flux would scale it straight back up, so suspend it first
   (`flux get kustomizations` shows the name):
   `flux suspend kustomization <name>` then
   `kubectl -n ruilingen scale deploy/ruilingen --replicas=0`
3. Keep what's there now, then put the dump back:
   ```bash
   kubectl -n ruilingen exec ruilingen-db-0 -- sh -c \
     'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > broken-$(date +%Y%m%d-%H%M).dump
   kubectl -n ruilingen cp restore.dump ruilingen-db-0:/tmp/restore.dump
   kubectl -n ruilingen exec ruilingen-db-0 -- sh -c \
     'pg_restore --clean --if-exists --no-owner -U "$POSTGRES_USER" -d "$POSTGRES_DB" /tmp/restore.dump && rm /tmp/restore.dump'
   ```
4. Start again: `kubectl -n ruilingen scale deploy/ruilingen --replicas=2` and
   `flux resume kustomization <name>`. Check `/healthz` and the board.
5. Everything since that hour is gone: tell colleagues to check their swaps from after it.
   Delete `broken-….dump` later, once you're sure.

**Before something risky** (a release with a schema change, a big Beheer change), take a dump
you can go back to:
```bash
kubectl -n ruilingen exec ruilingen-db-0 -- sh -c \
  'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > ruilingen-$(date +%Y%m%d-%H%M)-voor-release.dump
```

## 4. Practise once

Do section 3 once on a quiet evening, on the test copy (`ruilingen-test`, pod
`ruilingen-test-db-0`) with a dump from a minute ago, and time it. After that it's
a chore, not a crisis.

## Messages to colleagues

Down:
> Ruilingen is even niet bereikbaar. Ruil zolang zoals vroeger (via de groep / planning). Ik
> laat het weten als het weer werkt.

Back:
> Ruilingen werkt weer. Ruilingen die je in de tussentijd anders hebt geregeld hoef je er niet
> alsnog in te zetten.

Data restored:
> Ruilingen is teruggezet naar [tijd]. Heb je daarna iets geplaatst of bevestigd? Kijk even of
> het er nog staat en zet het anders opnieuw.
