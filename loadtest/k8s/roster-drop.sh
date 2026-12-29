#!/usr/bin/env bash
# Fire the roster drop at the TEST copy, from inside the cluster (loadtest/README.md).
#   loadtest/k8s/roster-drop.sh 60         seed 60 colleagues, run, check the data
#   loadtest/k8s/roster-drop.sh --remove   delete the load users and everything the test made
# Live charts during the run: http://localhost:8089. Ctrl-C stops the load straight away.
set -euo pipefail
cd "$(dirname "$0")/../.."
k() { kubectl --context homelab -n ruilingen-test "$@"; } # only ever the test copy
seed() { k exec -i deploy/ruilingen-test -- python - --this-is-a-test-database "$@" <scripts/seed_load.py; }
stop() {
  k delete --ignore-not-found job/ruilingen-loadtest configmap/ruilingen-loadtest secret/ruilingen-load-users
}

if [ "${1:-}" = "--remove" ]; then
  stop
  seed --remove
  exit
fi
users=${1:?how many colleagues? e.g. 60}

stop
trap 'kill $(jobs -p) 2>/dev/null; stop' EXIT
trap 'exit 130' INT TERM
seed --users "$users" --shifts-each 1 --out - >loadtest/users.json
k create configmap ruilingen-loadtest --from-file=loadtest/locustfile.py --from-file=loadtest/roster_drop.py
k create secret generic ruilingen-load-users --from-file=users.json=loadtest/users.json
k set env --local -f loadtest/k8s/job.yaml -o yaml SCENARIO=/load/roster_drop.py \
  LOCUST_HEADLESS- LOCUST_AUTOSTART=true LOCUST_AUTOQUIT=10 \
  DROP_AFTER=30 HOLD=110 | k apply -f -
k wait --for=condition=ready --timeout=3m pod -l job-name=ruilingen-loadtest
echo "$(date +%T) started; everyone posts about 30 seconds from now. Charts: http://localhost:8089"
k port-forward job/ruilingen-loadtest 8089:8089 >/dev/null 2>&1 &
while sleep 10; do date +%T; k top pod --no-headers || true; done &
k logs -f job/ruilingen-loadtest
echo "== is the data right?"
seed --check
echo "== the app pods (restarts should not have gone up)"
k get pods
