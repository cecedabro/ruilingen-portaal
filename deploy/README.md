# Deployment

**Live** at https://ruilingen.app, on the k3s homelab, deployed by Flux.

- **Live manifests:** [`cecedabro/homelab`](https://github.com/cecedabro/homelab) →
  `apps/ruilingen/` and `apps/network-policies/ruilingen.yaml`.
- **`deploy/homelab/` here is only a reference copy** of those. Changing it deploys nothing; the
  homelab repo has to be changed separately (see [Manifest changes](#manifest-changes)).

## How a release reaches the cluster

```mermaid
flowchart TD
    A["git tag vX.Y.Z<br/>git push origin vX.Y.Z"] --> B["GitHub Actions (ci.yml)<br/>tests, then build + push<br/>ghcr.io/cecedabro/ruilingen-portaal:X.Y.Z<br/>(also :X.Y and :latest)"]
    B --> C["Flux ImageRepository scans ghcr every 5 min<br/>ImagePolicy picks the newest ^X.Y.Z$ (semver >= 0.1.0)"]
    C --> D["Flux ImageUpdateAutomation commits the new tag<br/>to cecedabro/homelab (author: fluxcdbot)"]
    D --> E["normal Flux sync"]
    E --> F["namespace ruilingen:<br/>pods replaced one at a time, migrations run, app starts"]
```

- **Deploys are release-only.** Production only takes a full `X.Y.Z` image, built from a
  `vX.Y.Z` tag on `main`. Pushes to `dev` build `dev-<timestamp>-<sha>` images for the test copy;
  pushes to `main` build nothing.
- Expect the new version live within ~5–10 minutes of the image appearing.
- Renovate is disabled for this image; Flux image automation does the bump.
- Flux config: `homelab/apps/flux/image-automation.yaml`.

### Branches
| Branch | What it is | Deploys to |
|---|---|---|
| `dev` (default) | where pull requests land; may be unfinished | test.ruilingen.app, automatically on every push |
| `main` | what's live, or about to be | nothing by itself; a `vX.Y.Z` tag on it goes to ruilingen.app |

Both are protected the same way: pull request, the owner's review, green CI.

### Releasing
1. **Try it on test.** Everything on `dev` should have been on test.ruilingen.app for a while.
2. **Release notes.** On `dev`, move the "Unreleased" part of [`CHANGELOG.md`](../CHANGELOG.md)
   under the new version and date. Call out explicitly:
   - **schema change** (rollback then needs a database restore, see below; the migration must
     also work for the previous release, which keeps running during the rolling deploy)
   - **new secret key** (must be in OpenBao *before* the release, see below)
   - **manifest change** (new env var, port, probe, volume, ...)
3. **Release pull request** from `dev` into `main`, titled "Release 0.16.0", with the changelog
   entry as description. Merge it with a **merge commit** (not squash or rebase), so `dev` and
   `main` keep the same history.
   ```bash
   gh pr create --base main --head dev --title "Release 0.16.0" --body-file <(…changelog entry…)
   gh pr merge --merge
   ```
4. **Schema change?** Take a dump first, so a rollback has the exact state from before it
   ([runbook](../docs/runbook.md), "Before something risky").
5. **Tag `main`** and push the tag (CI refuses a tag that isn't on `main`):
   ```bash
   git switch main && git pull && git tag v0.16.0 && git push origin v0.16.0
   ```
6. **Check:** `kubectl -n ruilingen get pods` (two `ruilingen-…` pods, Ready) and
   https://ruilingen.app/healthz → `ok`.

### Hotfix
Something live is broken and `dev` has unfinished work: branch from `main`, pull request into
`main`, tag a patch version (`v0.16.1`). Then bring it back to `dev`
(`gh pr create --base dev --head main`, merge commit). CI warns on `main` until `dev` has it.

### Rollback
Pin the previous tag in `homelab/apps/ruilingen/deployment.yaml` (and suspend the
ImageUpdateAutomation, or Flux bumps it back to the newest release). Migrations only go
forward: **if the bad release changed the schema, also restore the database** from the dump
taken before it ([runbook](../docs/runbook.md)). The [changelog](../CHANGELOG.md) says which
releases changed the schema.

## Test copy
A throwaway copy at https://test.ruilingen.app follows every push to `dev`; see
[`homelab-test/README.md`](homelab-test/README.md). Try changes there before releasing.
Contributors get in via the Cloudflare Access allow list plus a join link; see
[Giving a contributor access](homelab-test/README.md#giving-a-contributor-access).

## Runtime contract
Things the cluster relies on. Changing any of them is a manifest change.

| What | Value |
|---|---|
| Replicas / strategy | **2**, **RollingUpdate** (maxUnavailable 0), PodDisruptionBudget minAvailable 1; one uvicorn worker per pod |
| Port | **8000** (Service `ruilingen` :80 → 8000) |
| Health | `GET /healthz` → 200 `ok`, **no auth** (readiness + liveness probes, Homepage status dot) |
| User / filesystem | non-root **UID 10001**, **read-only root filesystem**; only `/tmp` (emptyDir) writable |
| Database | Postgres 16 in the `ruilingen-db` pod (StatefulSet, `postgres.yaml`), `DATABASE_URL` from the secret; migrations run at container start under an advisory lock, forward only, and must work for the previous release too |
| Proxy | Cloudflare tunnel: plain HTTP from cloudflared with `X-Forwarded-Proto/For`. The entrypoint keeps `--proxy-headers --forwarded-allow-ips='*'`, so `request.client.host` is the real client IP (from `X-Forwarded-For`); use that for any per-IP rate limiting |
| `BASE_URL` | `https://ruilingen.app` |
| `MAIL_BACKEND` | `smtp` (Resend; `SMTP_USERNAME`/`SMTP_PASSWORD` from OpenBao `ruilingen/app`). The test copy: `none` |

### Secrets
From OpenBao via External Secrets: the app gets the `ruilingen-app` Secret (`envFrom`), built
from `secret/ruilingen/app` and `secret/ruilingen/db`; the database pod gets `ruilingen-db`
from `secret/ruilingen/db` ([externalsecret.yaml](homelab/apps/ruilingen/externalsecret.yaml),
[externalsecret-db.yaml](homelab/apps/ruilingen/externalsecret-db.yaml)).

| Key | Status |
|---|---|
| `SESSION_SECRET` | set. Never rotate casually: it logs everyone out, and people without an email can only get back in with an admin-made link |
| `PLANNING_EMAIL` | set |
| `DATABASE_URL` | built by the ExternalSecret from `secret/ruilingen/db` (`POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, hex) |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | not set; only needed once mail is enabled (add them to the template too) |

**A new required secret key must be added in OpenBao before the release that needs it**, or the
pod fails to start. Say so in the release notes.

## Manifest changes
When a release needs one (new env var, new secret key, different port/probe, ...):
1. Update `deploy/homelab/` here, in the same PR as the code.
2. Mention it in the release notes.
3. Make the same change in the homelab repo **before or with** the release. Keep the Flux marker
   on the image line: `image: ghcr.io/cecedabro/ruilingen-portaal:X.Y.Z # {"$imagepolicy": "flux-system:ruilingen"}`

## Operations
- **First admin / lost admin access** (no mail needed):
  ```bash
  kubectl -n ruilingen exec deploy/ruilingen -- python -m app.cli admin-link "Your Name"
  ```
  prints a one-time login link (60 min).
- **Join link** for the group chat: on the Beheer page, or
  `kubectl -n ruilingen exec deploy/ruilingen -- python -m app.cli join-link`.
- **Logs:** `kubectl -n ruilingen logs deploy/ruilingen`.
- **Restart:** `kubectl -n ruilingen rollout restart deploy/ruilingen` (one pod at a time).
- **Backups:** Homelab's hourly `pg_dump -Fc` CronJob, plus Longhorn's nightly backup of the
  database volume to the NAS (7 kept) and an off-site copy. Restoring:
  [docs/runbook.md](../docs/runbook.md).
- **Database peek:** `kubectl -n ruilingen exec -it ruilingen-db-0 -- sh -c 'psql -U "$POSTGRES_USER" "$POSTGRES_DB"'`.

## Switching to Postgres (once)

Until the release that brings Postgres, the app kept everything in a SQLite file on the
`ruilingen-data` volume. The switch takes about 15 minutes of downtime, announced to colleagues
beforehand. It's done first on the test copy, then the same way in production.

**The rule:** the app's Deployment goes to **0 replicas before the image changes**, so the new
image never runs with the old manifest (old SQLite `DATABASE_URL`) and the old image never runs
on Postgres. The move Job runs in between, by hand.

**Before:** OpenBao has `secret/ruilingen/db` (test: `ruilingen/test-db`); the database
(`postgres.yaml`, `externalsecret-db.yaml`) and its network policy are live and `ruilingen-db-0`
is Ready. The database only lets in the app pods and pods labelled `ruilingen-db-client=true`
(the move Job, the `pg_dump` job); outgoing traffic isn't restricted, so the Job can resolve
names and pull its image.

1. **Down, on the new manifest.** Post the "down" message
   ([runbook](../docs/runbook.md#messages-to-colleagues)). In homelab, commit the new Deployment
   from `deploy/homelab/` (no SQLite `DATABASE_URL`, no `/data`) **with `replicas: 0`**, and the
   new `ruilingen-app` ExternalSecret that builds `DATABASE_URL`. Flux applies it: the app is
   down from here.
2. **The new image arrives at 0 replicas.** Production: tag the release (test: merge into `dev`);
   Flux writes the new image tag into the Deployment, which stays at 0.
3. **Wait until the old volume is detached**, or the Job can't mount it (ReadWriteOnce):
   ```bash
   kubectl -n ruilingen get pods                       # no ruilingen-… app pod left
   kubectl get volumeattachments | grep "$(kubectl -n ruilingen get pvc ruilingen-data -o jsonpath='{.spec.volumeName}')"
   ```
   The second command prints nothing once it's detached (Longhorn's UI shows "Detached").
4. **Move the data.** The Job copies the SQLite file to its `/tmp` (2Gi) and reads the copy, so
   check the file fits. Without starting anything on the volume, Longhorn says how much of it is
   used (the database is at most that):
   ```bash
   PV=$(kubectl -n ruilingen get pvc ruilingen-data -o jsonpath='{.spec.volumeName}')
   kubectl -n longhorn-system get volumes.longhorn.io "$PV" -o jsonpath='{.status.actualSize}{"\n"}'
   ```
   That's bytes; well under 2 GB (2,000,000,000) is fine, and it can't be more than the 1Gi
   volume. Then put the new image tag (the one Flux just set) in
   [move-from-sqlite-job.yaml](homelab/apps/ruilingen/move-from-sqlite-job.yaml) (test:
   [the test copy's](homelab-test/apps/ruilingen-test/move-from-sqlite-job.yaml)) and run it:
   ```bash
   kubectl -n ruilingen apply -f move-from-sqlite-job.yaml
   kubectl -n ruilingen logs -f job/ruilingen-move-from-sqlite
   ```
   It creates the tables, copies everything in one transaction, then compares every table row
   by row and value by value, and ends with `klopt: elke tabel en elke waarde is gelijk`.
   - A copy error (a value Postgres refuses): nothing was copied; the log names the row.
   - `VERSCHIL …` lines and `klopt NIET`: the data is in Postgres but differs. **Don't go up**:
     empty the database (`drop schema public cascade; create schema public;` as the owner of
     `ruilingen`), fix the cause, run the Job again.
   The SQLite file is only read, also when the old app left changes in `ruilingen.db-wal`:
   those are copied along and included.
5. **Up.** Commit `replicas: 2` in homelab. Check: two pods `1/1 Running`, `/healthz`, log in,
   the board shows the shifts, a test reaction works. Post the "back" message.

**Going back (same day only):** Deployment to 0, then the previous image with the old
Deployment (SQLite on `ruilingen-data`). Anything entered on Postgres in the meantime is lost.
**Afterwards:** the old `ruilingen-data` PVC stays until the owner says the move worked (about
two weeks); then delete it and `pvc.yaml`.

## Enabling notification mail

Optional. When on, colleagues can add an email address on Account (confirmed with a link)
and then get **one kind of mail: "someone reacted to your shift"**. Everything else stays in
the bell. No app release is needed; it's configuration only.

1. **Resend** (or any SMTP provider): create an account at resend.com, then *Domains → Add
   domain* → `ruilingen.app`, region EU.
2. **DNS:** Resend shows 3–4 records (an MX and TXT for `send.ruilingen.app`, a DKIM TXT
   `resend._domainkey`). Add them in Cloudflare DNS for `ruilingen.app` as **DNS only** (grey
   cloud). Also add DMARC: `_dmarc` TXT `v=DMARC1; p=quarantine;`. Wait until Resend says
   *Verified* (usually minutes).
3. **API key:** Resend → *API Keys → Create*, permission *Sending access*, domain
   `ruilingen.app`.
4. **OpenBao** `secret/ruilingen/app`: add `SMTP_USERNAME` = `resend` and `SMTP_PASSWORD` =
   the API key. Then force the sync:
   `kubectl -n ruilingen annotate externalsecret ruilingen-app force-sync=$(date +%s) --overwrite`
5. **Homelab** `apps/ruilingen/deployment.yaml` (keep the `$imagepolicy` marker line as is):
   ```yaml
   - name: MAIL_BACKEND
     value: smtp
   - name: MAIL_FROM
     value: Ruilingen <noreply@ruilingen.app>
   - name: SMTP_HOST
     value: smtp.resend.com
   - name: SMTP_PORT
     value: "587"
   ```
   Commit; Flux restarts the pod with mail on (do step 4 first, or the mail settings are
   empty).
6. **Check:** on Account an email field appears; add your own address, confirm it, and let
   someone react to a test shift. Errors show in `kubectl -n ruilingen logs deploy/ruilingen`.

Turning it off again: `MAIL_BACKEND=none`.
