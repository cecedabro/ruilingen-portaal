# Runbook: when something goes wrong

Calm first: Ruilingen being down means colleagues swap the old way for a while. Nobody misses a
shift because of it. The one thing worth protecting is the data, and that has three layers:

| Layer | How often | Kept | Where | Covers |
|---|---|---|---|---|
| `pg_dump` (Homelab's CronJob)* | hourly / daily 03:00 | 72 / 14 | PVC `ruilingen-db-dumps` | bugs, mistakes |
| Longhorn backup of `ruilingen-db` | nightly 02:00 | 7 | NAS | volume / node loss |
| Off-site copy | nightly 05:00 | | Backblaze B2 (encrypted) | house / NAS loss |

\* **Provisional** until Homelab confirms the CronJob is live: the details below follow its plan.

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

*Provisional: the dump job's names below follow Homelab's plan; check `apps/ruilingen/` in the
homelab repo once it's live.* A CronJob in `ruilingen` writes `pg_dump -Fc` files to the PVC
`ruilingen-db-dumps` (Longhorn, so the nightly NAS/B2 backup carries them too):

- `/dumps/hourly/ruilingen-YYYYmmdd-HH.dump`: every hour, **UTC** (an hour behind Amsterdam in
  winter, two in summer), the last 72;
- `/dumps/daily/ruilingen-YYYYmmdd.dump`: from the 03:00 run, the last 14.

Dumps contain real colleagues: don't copy them to shared places.

1. Stop the app. Flux would scale it straight back up, so suspend it first
   (`flux get kustomizations` shows the name):
   `flux suspend kustomization <name>` then
   `kubectl -n ruilingen scale deploy/ruilingen --replicas=0`
2. Start a restore pod: it may reach the database (label `ruilingen-db-client=true`), mounts the
   dumps, and has the database login from the `ruilingen-db` Secret:
   ```bash
   kubectl -n ruilingen run restore --rm -it --restart=Never --image=postgres:16.15 \
     --labels=ruilingen-db-client=true --overrides='{"spec":{
       "volumes":[{"name":"dumps","persistentVolumeClaim":{"claimName":"ruilingen-db-dumps"}}],
       "containers":[{"name":"restore","image":"postgres:16.15","stdin":true,"tty":true,
         "command":["bash"],"envFrom":[{"secretRef":{"name":"ruilingen-db"}}],
         "env":[{"name":"PGHOST","value":"ruilingen-db"}],
         "volumeMounts":[{"name":"dumps","mountPath":"/dumps"}]}]}}'
   ```
3. Inside it: find the last good hour, keep what's there now, then restore:
   ```bash
   export PGUSER=$POSTGRES_USER PGPASSWORD=$POSTGRES_PASSWORD PGDATABASE=$POSTGRES_DB
   ls -l /dumps/hourly/ | tail -24
   pg_dump -Fc > /tmp/broken.dump        # only lives as long as this pod; copy it out if you want it
   pg_restore --clean --if-exists --no-owner -d "$PGDATABASE" /dumps/hourly/ruilingen-YYYYmmdd-HH.dump
   exit
   ```
   A dump on your own computer (the one from "Before something risky"): from a second terminal,
   `kubectl -n ruilingen cp ruilingen-…-voor-release.dump restore:/tmp/restore.dump`, and
   restore `/tmp/restore.dump`.
4. Start again: `kubectl -n ruilingen scale deploy/ruilingen --replicas=2` and
   `flux resume kustomization <name>`. Check `/healthz` and the board.
5. Everything since that hour is gone: tell colleagues to check their swaps from after it.

**Before something risky** (a release with a schema change, a big Beheer change), take a dump
you can go back to:
```bash
kubectl -n ruilingen exec ruilingen-db-0 -- sh -c \
  'pg_dump -Fc -U "$POSTGRES_USER" "$POSTGRES_DB"' > ruilingen-$(date +%Y%m%d-%H%M)-voor-release.dump
```
It holds real colleagues' data: keep it on your own computer only and delete it once the
release has proven itself.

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
