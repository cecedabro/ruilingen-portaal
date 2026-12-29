"""Load test "the roster drops": everyone posts their shifts in the same second.

Run it like locustfile.py (same users.json, same settings; loadtest/README.md, "Roster drop"):

    loadtest/.venv/bin/locust -f loadtest/roster_drop.py --host http://localhost:8765 --headless

1. Everyone logs in and opens Plaatsen, form filled in, waiting.
2. DROP_AFTER seconds after the start: all of them tap "Plaatsen" at the same instant, and then
   post the rest of their SHIFTS_EACH shifts, a few seconds apart.
3. The scramble: every RUSH_SECONDS all of them go for the same popular shift while its owner
   confirms; in between they look around, take other shifts and confirm reactions.

Every posted shift gets its own note ("Roosterdrop Load 07 #2"), so `seed_load --check` can tell
whether each one was saved exactly once; compare its count with "posted" at the end of the run.

Meanwhile everyone's phone keeps the live board up to date, as app.js does (LIVE=0: not).

Extra settings: DROP_AFTER (45), SHIFTS_EACH (5), LIVE (1), HOLD (180: how long the whole run
takes after the ramp, so including the wait).
"""

import os
import random
import re
import time
from datetime import date, timedelta

import gevent
import locustfile as base  # as a module, so Locust doesn't also start its Colleague
import requests
from locust import events

DROP_AFTER = int(os.environ.get("DROP_AFTER", "45"))
SHIFTS_EACH = int(os.environ.get("SHIFTS_EACH", "5"))
LIVE = os.environ.get("LIVE", "1") == "1"

drop_at = 0.0
posted = 0


@events.init.add_listener
def _wait_for_the_app(environment, **_kw):
    """A new pod can't reach the app until the NetworkPolicy knows it, a few seconds later."""
    for _ in range(60):
        try:
            if requests.get(f"{environment.host}/healthz", timeout=2).ok:
                return
        except requests.RequestException as e:
            print(f"waiting for the app: {type(e).__name__}", flush=True)
        time.sleep(1)
    raise SystemExit(f"{environment.host} can't be reached")


@events.test_start.add_listener
def _set_the_clock(**_kw):
    global drop_at
    drop_at = time.time() + DROP_AFTER


class RosterDrop(base.Colleague):
    def drop(self):
        """This colleague's whole evening: post everything, then scramble until the run ends."""
        if LIVE:
            for watch in (self.watch_the_board, self.watch_the_bell):
                watcher = gevent.spawn(watch)
                self.environment.events.test_stop.add_listener(
                    lambda watcher=watcher, **_kw: watcher.kill(block=False)
                )
        self.page("/plaatsen")
        gevent.sleep(max(0, drop_at - time.time()))
        self.client.close()  # fresh connection, see locustfile.post_a_shift
        for n in range(1, SHIFTS_EACH + 1):
            if n > 1:
                gevent.sleep(random.uniform(3, 10))  # typing the next one in
                self.page("/plaatsen")
            self.post_mine(n, "drop: first post" if n == 1 else "drop: next posts")
        while True:
            self.rush()
            for action in random.sample([self.geven, self.take_a_shift, self.confirm], 2):
                self.wait()
                action()

    def watch_the_board(self):
        """Like app.js on an open board: what's on it every 5 seconds, then the changed cards."""
        known = {}
        while True:
            gevent.sleep(random.uniform(4, 6))
            with self.client.get("/live/aangeboden", name="live", catch_response=True) as r:
                if r.status_code != 200 or "/login" in r.url:
                    r.failure(f"{r.status_code} {r.url}")
                    continue
                cards = dict(r.json()["cards"])
            new = [str(i) for i, stamp in cards.items() if known.get(i) != stamp][:200]
            if new:
                url = "/live/aangeboden?kaarten=" + ",".join(new)
                self.client.get(url, name="live: changed cards")
            known = {i: s for i, s in cards.items() if str(i) in new or i in known}

    def watch_the_bell(self):
        """Like app.js on every page: any news, once a second."""
        while True:
            gevent.sleep(random.uniform(0.9, 1.1))
            with self.client.get("/live/meldingen", name="live: bell", catch_response=True) as r:
                if r.status_code != 200 or "/login" in r.url:
                    r.failure(f"{r.status_code} {r.url}")

    def post_mine(self, n: int, name: str):
        global posted
        start, end = random.choice(base.TIMES)
        with self.client.post(
            "/plaatsen",
            data={
                "kind": "offer",
                "day": (date.today() + timedelta(days=random.randint(2, 30))).isoformat(),
                "code": random.choice(base.TYPES),
                "start": start,
                "end": end,
                "mode": random.choice(["give", "give", "both"]),
                "note": f"Roosterdrop {self.account} #{n}",
            },
            name=name,
            allow_redirects=False,
            headers=self._post_headers(),
            catch_response=True,
        ) as r:
            self._insecure_cookies()
            if r.status_code != 303:  # 422 = the form came back with a broken rule
                found = re.search(r'class="error"[^>]*>([^<]*)', r.text or "")
                detail = found.group(1) if found else repr(r.error)
                r.failure(f"{r.status_code}: {detail}")
                return
            target = r.headers["location"]
        posted += 1
        self.page(target, name=f"{name} → page")


RosterDrop.tasks = [RosterDrop.drop]  # only this, not the everyday tasks it inherits


class Shape(base.RampAndHold):
    pass


@events.quitting.add_listener
def _print_posted(**_kw):
    print(f"\nposted: {posted} shifts (seed_load --check should count the same)")
