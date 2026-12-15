"""Load test for Ruilingen: ~50 colleagues using the board at the same time.

Run it as described in loadtest/README.md. In short:

    .venv/bin/python -m scripts.seed_load --this-is-a-test-database     # loadtest/users.json
    loadtest/.venv/bin/locust -f loadtest/locustfile.py --host http://localhost:8000

Every simulated colleague logs in once with their own one-time token from users.json (made by
scripts/seed_load.py) and then behaves like a person on a busy evening: mostly looking at the
boards (Geven = /aangeboden, Nemen = /gezocht) and Mijn, sometimes posting a shift, taking one,
proposing a swap, withdrawing, confirming a reaction on their own shift. And every RUSH_SECONDS
a "rush": everyone who picked the rush task waits for the same moment and reacts to the same
shift, while its owner confirms the first reaction. That's the race the app must get right.
Halfway between two rushes there's a "roster release": everyone who picked that task posts a
shift in the same instant.

How the app is driven, exactly like a phone without JavaScript tricks:
- POST → 303 → GET: each POST is sent without following the redirect, then the redirected
  page is fetched. The outcome is the flash message on that page.
- A broken rule is a normal 303 with an error flash. Messages that mean "someone else was
  faster" are expected under load and only counted; any other error flash is a failure.
- CSRF: the app checks Origin on POSTs only if it is present. We send ORIGIN if set (it must
  then equal the app's BASE_URL), otherwise none, like a non-browser client.
- After a full page load app.js prefetches the other tabs (X-Prefetch). With PREFETCH=1
  (default) the test does the same, so the request mix matches real phones.

Environment:
    USERS_FILE      path to users.json (default: next to this file)
    USERS, RAMP, HOLD
                    profile: USERS simulated colleagues (default: all in users.json), started
                    over RAMP seconds (10), then HOLD seconds (180) at full strength
    WAIT_MIN, WAIT_MAX
                    think time between two actions per user, seconds (default 1 and 4)
    RUSH_SECONDS    seconds between rushes (default 20)
    PREFETCH        1/0, emulate app.js tab prefetching (default 1)
    ORIGIN          send this Origin header on POSTs (default: none)
    CF_ACCESS_CLIENT_ID / CF_ACCESS_CLIENT_SECRET
                    Cloudflare Access service token for test.ruilingen.app. Sent as headers,
                    never logged.
"""

import itertools
import json
import os
import random
import re
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

import gevent
from locust import HttpUser, LoadTestShape, between, events, task
from locust.exception import StopUser

HERE = Path(__file__).resolve().parent
USERS = json.loads(Path(os.environ.get("USERS_FILE", HERE / "users.json")).read_text())
RUSH_SECONDS = int(os.environ.get("RUSH_SECONDS", "20"))
PREFETCH = os.environ.get("PREFETCH", "1") == "1"
ORIGIN = os.environ.get("ORIGIN", "")
TABS = ["/aangeboden", "/gezocht", "/mijn", "/plaatsen"]
TYPES = ["H", "HG", "GH", "G", "CGH", "CH", "R", "PH"]
TIMES = [("19:10", "22:30"), ("18:30", "23:00"), ("11:30", "15:00"), ("17:30", "23:45")]
MAX_OWN_OPEN = 20  # the app allows 30 open shifts per person; stay well below

# "Someone else was faster" and similar: correct answers to a race, not failures.
EXPECTED = {
    "Je hebt hier al op gereageerd.",
    "Deze dienst is net aan iemand anders gegeven.",
    "Deze reactie is al ingetrokken of afgehandeld.",
    "Deze reactie is net ingetrokken.",
    "Deze reactie is al afgehandeld.",
    "Deze dienst bestaat niet meer.",
    "Deze dienst is al afgesloten.",
    "Kies een van je eigen aangeboden diensten.",
}

FLASH = re.compile(r'<div class="flash (?P<kind>\w+)"[^>]*>(?P<text>[^<]*)</div>')
GIVE_FORM = re.compile(r'<form class="inline" method="post" action="/listings/(\d+)/react">')
PROPOSAL_FORM = re.compile(r'action="/listings/(\d+)/react" data-source=')
ACCEPT = re.compile(r'action="/reactions/(\d+)/accept"')
WITHDRAW = re.compile(r'action="/reactions/(\d+)/withdraw"')
REMOVE = re.compile(r'action="/listings/(\d+)/remove"')

_next_account = itertools.count()
outcomes: Counter = Counter()  # flash texts per action, printed at the end


def cf_headers() -> dict:
    cid, secret = os.environ.get("CF_ACCESS_CLIENT_ID"), os.environ.get("CF_ACCESS_CLIENT_SECRET")
    return {"CF-Access-Client-Id": cid, "CF-Access-Client-Secret": secret} if cid else {}


def rush_listing(now: float) -> dict:
    """The rush shift of the window that starts at the next RUSH_SECONDS boundary."""
    window = int(now // RUSH_SECONDS) + 1
    return USERS["rush"][window % len(USERS["rush"])]


class Colleague(HttpUser):
    # Seconds between two actions. Default 1-4: much faster than a real person, on purpose.
    wait_time = between(float(os.environ.get("WAIT_MIN", 1)), float(os.environ.get("WAIT_MAX", 4)))

    def on_start(self):
        index = next(_next_account)
        if index >= len(USERS["users"]):
            # More simulated users than tokens: don't burn a login attempt (rate limiter).
            raise StopUser(f"only {len(USERS['users'])} accounts in users.json")
        account = USERS["users"][index]
        self.account = account["name"]
        self.client.headers.update(cf_headers())
        self.own_open = 3  # what seed_load gives everyone
        r = self.client.post(
            f"/login/{account['token']}",
            data={"next": ""},
            allow_redirects=False,
            name="/login/[token]",
            headers=self._post_headers(),
        )
        self._insecure_cookies()
        if r.status_code != 303 or r.headers.get("location") != "/aangeboden":
            # A used or expired token. Stop the whole run instead of trying the next account:
            # failed logins count towards the per-IP limiter, and all users share one IP.
            events.request.fire(
                request_type="LOGIN",
                name="login failed (re-run seed_load)",
                response_time=0,
                response_length=0,
                exception=Exception(f"{self.account}: {r.status_code} {r.headers.get('location')}"),
            )
            self.environment.runner.quit()
            raise StopUser()
        self.page("/aangeboden")

    # ------------------------------------------------------------------ plumbing

    def _post_headers(self) -> dict:
        return {"Origin": ORIGIN} if ORIGIN else {}

    def _insecure_cookies(self):
        """In-cluster we talk plain HTTP to the Service while BASE_URL is https, so the session
        cookie is marked Secure and would never be sent back. Drop the flag (test client only)."""
        for cookie in self.client.cookies:
            cookie.secure = False

    def page(self, path: str, name: str | None = None, prefetch: bool = True) -> str:
        """A full page load: the page, then (like app.js) the other tabs in the background."""
        with self.client.get(path, name=name or path.split("#")[0], catch_response=True) as r:
            self._insecure_cookies()
            if r.status_code != 200 or "/login" in r.url:
                r.failure(f"{r.status_code} {r.url}")
            text = r.text
        if PREFETCH and prefetch:
            here = path.split("#")[0].split("?")[0]
            for tab in TABS:
                if tab != here:
                    self.client.get(tab, headers={"X-Prefetch": "1"}, name="prefetch " + tab)
                    self._insecure_cookies()
        return text

    def act(self, path: str, name: str, data: dict | None = None) -> str:
        """POST a form, follow the 303 like a browser, return the flash text."""
        with self.client.post(
            path,
            data=data or {},
            name=name,
            allow_redirects=False,
            headers=self._post_headers(),
            catch_response=True,
        ) as r:
            self._insecure_cookies()
            if r.status_code != 303:
                r.failure(f"{r.status_code}: {r.text[:200] or repr(r.error)}")
                return ""
            target = r.headers["location"]
        found = FLASH.search(self.page(target, name=f"{name} → page"))
        kind, text = (found["kind"], found["text"]) if found else ("none", "")
        outcomes[(name, kind, text)] += 1
        if kind == "error" and text not in EXPECTED:
            events.request.fire(
                request_type="RULE",
                name=f"{name}: unexpected message",
                response_time=0,
                response_length=0,
                exception=Exception(text),
            )
        return text

    # ------------------------------------------------------------------ looking

    @task(30)
    def geven(self):
        self.page("/aangeboden")

    @task(12)
    def nemen(self):
        self.page("/gezocht")

    @task(15)
    def mijn(self):
        self.page("/mijn")

    @task(3)
    def meldingen(self):
        self.page("/meldingen", prefetch=False)

    # ------------------------------------------------------------------ doing

    @task(8)
    def take_a_shift(self):
        """ "Overnemen" on a random give-away on Geven."""
        ids = GIVE_FORM.findall(self.page("/aangeboden"))
        if ids:
            lid = random.choice(ids)
            self.act(f"/listings/{lid}/react", "/listings/[id]/react", {"next": "/aangeboden"})

    @task(3)
    def propose_a_swap(self):
        """ "Ruil voorstellen" on Geven, or "Ik heb er een" on Nemen, with a typed-in shift."""
        board = random.choice(["/aangeboden", "/gezocht"])
        ids = PROPOSAL_FORM.findall(self.page(board))
        if not ids:
            return
        start, end = random.choice(TIMES)
        day = date.today() + timedelta(days=random.randint(2, 20))
        self.act(
            f"/listings/{random.choice(ids)}/react",
            "/listings/[id]/react (ruil)",
            {
                "next": board,
                "offer_type": random.choice(TYPES),
                "offer_date": day.isoformat(),
                "offer_start": start,
                "offer_end": end,
            },
        )

    @task(5)
    def post_a_shift(self, name: str = "/plaatsen (post)", together: bool = False):
        if self.own_open >= MAX_OWN_OPEN:
            return self.take_one_down()
        self.page("/plaatsen")
        if together:  # the form is filled in; everyone taps "Plaatsen" at the same moment
            half = RUSH_SECONDS / 2
            gevent.sleep((half - time.time() % RUSH_SECONDS) % RUSH_SECONDS or RUSH_SECONDS)
            # uvicorn closes idle keep-alive connections after 5 s; a browser retries a POST
            # that hits one being closed, the test client doesn't. Start on a fresh one.
            self.client.close()
        day = (date.today() + timedelta(days=random.randint(2, 25))).isoformat()
        start, end = random.choice(TIMES)
        if random.random() < 0.75:
            data = {"kind": "offer", "day": day, "code": random.choice(TYPES)}
            data |= {"start": start, "end": end, "mode": random.choice(["give", "give", "both"])}
        else:
            data = {"kind": "wanted", "day": day, "codes": random.sample(TYPES, 2)}
            data |= {"daypart": "avond"}
        with self.client.post(
            "/plaatsen",
            data=data,
            name=name,
            allow_redirects=False,
            headers=self._post_headers(),
            catch_response=True,
        ) as r:
            self._insecure_cookies()
            if r.status_code != 303:  # 422 = the form came back with a broken rule
                found = FLASH.search(r.text) or re.search(r'class="error"[^>]*>([^<]*)', r.text)
                detail = found.group(0) if found else (r.text[:200] or repr(r.error))
                r.failure(f"{r.status_code}: {detail}")
                return
            target = r.headers["location"]
        self.own_open += 1
        self.page(target, name=f"{name} → page")

    @task(3)
    def roster_release(self):
        """The new roster is out: halfway between two rushes, everyone who picked this task
        posts a shift in the same instant (the write queue at its worst)."""
        self.post_a_shift(name="roster: post", together=True)

    def take_one_down(self):
        ids = REMOVE.findall(self.page("/mijn"))
        if ids:
            self.act(f"/listings/{random.choice(ids)}/remove", "/listings/[id]/remove")
            self.own_open -= 1

    @task(2)
    def withdraw(self):
        ids = WITHDRAW.findall(self.page("/mijn"))
        if ids:
            self.act(f"/reactions/{random.choice(ids)}/withdraw", "/reactions/[id]/withdraw")

    @task(4)
    def confirm(self):
        """The owner confirms the first reaction on one of their shifts (or declines one)."""
        page = self.page("/mijn")
        ids = ACCEPT.findall(page)
        if not ids:
            return
        if random.random() < 0.8:
            if self.act(f"/reactions/{ids[0]}/accept", "/reactions/[id]/accept") == (
                "Rond! Mail nu planning."
            ):
                self.own_open -= 1
        else:
            self.act(f"/reactions/{random.choice(ids)}/decline", "/reactions/[id]/decline")

    @task(4)
    def rush(self):
        """Wait for the next rush moment and go for that shift together with the others.
        The owner instead confirms the first reaction a moment later, while late ones still
        come in: the race between taking and confirming."""
        target = rush_listing(time.time())
        gevent.sleep(RUSH_SECONDS - time.time() % RUSH_SECONDS + random.uniform(0, 0.05))
        self.client.close()  # fresh connection, see post_a_shift
        lid = target["id"]
        if target["owner"] != self.account:
            self.act(f"/listings/{lid}/react", "rush: react", {"next": "/aangeboden"})
            return
        gevent.sleep(random.uniform(0.2, 1.0))
        card = self.page("/mijn").partition(f'id="l{lid}"')[2].split('<details class="shift')[0]
        ids = ACCEPT.findall(card)
        if ids:
            self.act(f"/reactions/{ids[0]}/accept", "rush: accept")


class RampAndHold(LoadTestShape):
    """The profile: ramp to USERS colleagues in RAMP seconds, hold for HOLD seconds, stop.
    (A shape in the locustfile replaces --users/--spawn-rate/--run-time.)"""

    users = int(os.environ.get("USERS", str(len(USERS["users"]))))
    ramp = int(os.environ.get("RAMP", "10"))
    hold = int(os.environ.get("HOLD", "180"))

    def tick(self):
        t = self.get_run_time()
        if t > self.ramp + self.hold:
            return None
        return self.users, max(1, self.users / max(1, self.ramp))


@events.quitting.add_listener
def _print_outcomes(environment, **_kw):
    if not outcomes:
        return
    print("\nOutcomes of actions (flash message on the page after the POST):")
    for (name, kind, text), n in sorted(outcomes.items()):
        print(f"  {n:6d}  {name:32s} {kind:5s} {text}")
