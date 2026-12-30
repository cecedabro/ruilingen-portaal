"""Live boards (services/live.py, GET /live/…): an open board hears what changed."""

import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import board, live
from tests.conftest import login, make_user
from tests.helpers import offer


@pytest.fixture
def always_fresh(monkeypatch):
    monkeypatch.setattr(live, "KEEP_SECONDS", 0)
    monkeypatch.setattr(live, "BELL_SECONDS", 0)


@pytest.fixture
def two():
    return (
        login(TestClient(app), make_user("Noor Bakker")),
        login(TestClient(app), make_user("Sam Visser")),
    )


def cards(client, query=""):
    """The cards on a live board by listing id, without the "Zaterdag avond" headings."""
    rows = client.get(f"/live/aangeboden{query}").json()["cards"]
    return {int(key): stamp for key, stamp in rows if not key.startswith("kop-")}


def test_a_new_shift_and_a_reaction_reach_someone_elses_open_board(always_fresh, two):
    noor, sam = two
    page = sam.get("/aangeboden").text
    assert 'data-live="/live/aangeboden"' in page and cards(sam) == {}

    offer(noor, 3, "HG")
    before = cards(sam)
    assert list(before) == [1]
    html = sam.get("/live/aangeboden?kaarten=1").text
    assert "Noor Bakker" in html and "Overnemen" in html and "<html" not in html

    sam.post("/listings/1/react", data={"next": "/aangeboden"})
    assert cards(sam)[1] != before[1]  # the card changed, so the stamp did
    assert "1 reactie" in noor.get("/live/aangeboden?kaarten=1").text
    assert "Je bent de eerste" in sam.get("/live/aangeboden?kaarten=1").text  # each their own view

    noor.post("/listings/1/remove")
    assert cards(sam) == {}
    assert 'id="l1"' not in sam.get("/live/aangeboden?kaarten=1").text


def test_page_and_live_agree_on_the_stamps_so_nothing_is_fetched_twice(always_fresh, two):
    noor, sam = two
    offer(noor, 3, "HG")
    offer(noor, 3, "R")
    page = sam.get("/aangeboden").text
    on_page = re.findall(r'id="l(\d+)" data-stamp="(\w+)"', page)
    assert {int(i): stamp for i, stamp in on_page} == cards(sam)


def test_headings_come_and_go_with_their_shifts(always_fresh, two):
    noor, sam = two
    offer(noor, 3, "HG", start="18:00")
    offer(noor, 3, "HG", start="13:00", end="17:00")
    state = sam.get("/live/aangeboden").json()
    keys = [key for key, _ in state["cards"]]
    assert [k.split("-")[-1] if "kop" in k else k for k in keys] == ["middag", "2", "avond", "1"]
    assert (state["shown"], state["total"]) == (2, 2)
    html = sam.get(f"/live/aangeboden?kaarten={keys[0]}").text
    assert f'id="l{keys[0]}"' in html and 'id="l2"' not in html
    noor.post("/listings/2/remove")
    assert keys[0] not in dict(sam.get("/live/aangeboden").json()["cards"])


def test_live_uses_the_filters_of_the_page_and_returns_to_it(always_fresh, two):
    noor, sam = two
    offer(noor, 3, "HG", mode="give")
    offer(noor, 4, "R", mode="give")
    assert list(cards(sam, "?soort=R")) == [2]
    assert sam.get("/live/aangeboden?soort=R").json()["total"] == 2
    html = sam.get("/live/aangeboden?soort=R&kaarten=1,2").text
    assert 'id="l2"' in html and 'id="l1"' not in html
    assert 'name="next" value="/aangeboden?soort=R"' in html


def test_sixty_open_boards_cost_one_query(two, monkeypatch):
    noor, sam = two
    offer(noor, 3, "HG")
    taken = []
    real = board.open_listings
    monkeypatch.setattr(board, "open_listings", lambda *a, **kw: taken.append(1) or real(*a, **kw))
    answers = [client.get("/live/aangeboden").json() for client in (noor, sam) * 30]
    assert len(taken) == 1 and all(a == answers[0] for a in answers)
    # The cards come from the same snapshot, after the request that loaded it has ended.
    assert "Overnemen" in sam.get("/live/aangeboden?kaarten=1").text
    assert len(taken) == 1


def test_a_page_is_newer_than_an_older_snapshot(two):
    """app.js ignores a snapshot from before the page, so your own new shift doesn't vanish."""
    noor, _ = two
    old = noor.get("/live/aangeboden").json()
    offer(noor, 3, "HG")
    page_at = int(re.search(r'data-live-at="(\d+)"', noor.get("/aangeboden").text)[1])
    assert noor.get("/live/aangeboden").json()["at"] == old["at"] < page_at


def test_live_needs_a_login_and_never_touches_the_cookie(two):
    """A background request that sets the session cookie could undo a logout or lose a message."""
    noor, _ = two
    for path in ("/live/meldingen", "/live/aangeboden", "/live/aangeboden?kaarten=1"):
        assert "set-cookie" not in noor.get(path).headers
    assert noor.get("/live/mijn").status_code == 404
    r = TestClient(app).get("/live/aangeboden", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")


def test_the_bell_hears_a_reaction_and_its_withdrawal(always_fresh, two):
    noor, sam = two

    def bell(client):
        return client.get("/live/meldingen").json()

    offer(noor, 3, "HG")
    quiet = bell(noor)
    assert (quiet["unread"], quiet["newest"]) == (0, None)

    sam.post("/listings/1/react", data={"next": "/aangeboden"})
    news = bell(noor)
    assert news["unread"] == 1 and news["stamp"] != quiet["stamp"]
    assert "Sam Visser" in news["newest"][1] and news["newest"][2] == "/mijn#l1"
    assert bell(sam)["unread"] == 0  # nobody else's business

    noor.get("/meldingen")  # read: the count goes, but nothing changed on Mijn
    assert bell(noor)["unread"] == 0 and bell(noor)["stamp"] == news["stamp"]

    sam.post("/reactions/1/withdraw", data={"next": "/aangeboden"})
    assert bell(noor)["stamp"] != news["stamp"]
