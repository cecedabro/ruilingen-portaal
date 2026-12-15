# Test copy (reference)

A second, throwaway Ruilingen at **https://test.ruilingen.app** for trying a change before it is
released. Same image and settings as production, but its own namespace (`ruilingen-test`), database,
secrets, and no mail. A banner on every page says "Testomgeving" (`ENVIRONMENT_LABEL`).

|  | production | test |
|---|---|---|
| URL | ruilingen.app | test.ruilingen.app (Cloudflare Access: only the owner) |
| Image | release tags `X.Y.Z` on `main` | every push to `dev` (`dev-<timestamp>-<sha>`) |
| Namespace / Secret | `ruilingen` / `ruilingen-app` | `ruilingen-test` / `ruilingen-test-app` |
| OpenBao | `ruilingen/app` | `ruilingen/test` (own `SESSION_SECRET`) |
| Backups | Longhorn daily + in-app hourly | none needed |
| Data | real | made up (`python -m app.cli demo-seed`) |

As with `deploy/homelab/`, these files are **only a reference copy**; the live ones go in
`cecedabro/homelab`.

## Files
- `apps/ruilingen-test/` namespace, PVC, ExternalSecret, Deployment + Service
- `apps/network-policies/ruilingen-test.yaml` same ingress rules as production
- `apps/flux/ruilingen-test-image-policy.yaml` follow `dev` builds

## Setup (done in the homelab repo and Cloudflare)
1. OpenBao `ruilingen/test`: `SESSION_SECRET` (new random, never production's) and
   `PLANNING_EMAIL` (made up, e.g. `planning@voorbeeld.nl`).
2. Copy `apps/ruilingen-test/` and the network policy into the homelab repo; add the ImagePolicy
   and let the existing ImageUpdateAutomation also update `apps/ruilingen-test/deployment.yaml`.
3. Cloudflare tunnel: public hostname `test.ruilingen.app` → `http://ruilingen-test.ruilingen-test.svc:80`.
4. Cloudflare Access: an application for `test.ruilingen.app`, policy "allow: the owner's email"
   (the `/healthz` path may stay open for a status check).
5. First start: `kubectl -n ruilingen-test exec deploy/ruilingen-test -- python -m app.cli admin-link "Test Beheerder"`
   and `... demo-seed`.

## Using it
Merge a pull request into `dev`, wait ~5 minutes, try it on test. When it's good, release it:
merge `dev` into `main` and tag `main` (see [`../README.md`](../README.md#releasing)).
To start over: delete the PVC data (or `kubectl -n ruilingen-test rollout restart` after
removing `/data/ruilingen.db`). Nothing on test matters.
