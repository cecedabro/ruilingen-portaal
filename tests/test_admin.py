"""Beheer: members, lists, removing listings."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import InvalidRequestError

from app.db import SessionLocal, engine
from app.main import app
from app.models import (
    InviteLink,
    Listing,
    ListingStatus,
    User,
    utcnow,
)
from app.services import appdata, members
from tests.conftest import login, make_user
from tests.helpers import (
    admin_client,
    new_link,
    notifications_for,
    post_offer,
)


def test_members_cannot_use_beheer(people):
    _, s_client = people["sanne"]
    for page in ("", "/leden", "/uitnodigen", "/mail", "/soorten", "/zalen"):
        assert s_client.get("/beheer" + page).status_code == 403
        assert TestClient(app).get("/beheer" + page, follow_redirects=False).status_code != 200
    assert s_client.post("/beheer/links", data={"role": "admin"}).status_code == 403


def test_admin_promotes_and_deletes_members(people):
    sanne, s_client = people["sanne"]
    daan, d_client = people["daan"]
    noor, n_client = people["noor"]
    admin, a = admin_client()
    a.post(f"/beheer/users/{sanne.id}/admin")
    assert s_client.get("/beheer").status_code == 200
    a.post(f"/beheer/users/{sanne.id}/admin")
    assert s_client.get("/beheer").status_code == 403

    listing = post_offer(d_client)
    n_client.post(f"/listings/{listing.id}/react")
    a.post(f"/beheer/users/{daan.id}/delete")
    with SessionLocal() as s:
        assert s.get(User, daan.id) is None and s.get(Listing, listing.id) is None
    assert any("weggehaald" in t for t in notifications_for(noor))
    assert d_client.get("/mijn", follow_redirects=False).status_code == 303

    # an admin can't delete themselves here, and the last admin can't be demoted or deleted
    a.post(f"/beheer/users/{admin.id}/delete")
    a.post(f"/beheer/users/{admin.id}/admin")
    with SessionLocal() as s:
        assert s.get(User, admin.id).is_admin
    r = a.post("/account/delete", data={"confirm": "verwijder"}, follow_redirects=True)
    assert "enige beheerder" in r.text


def test_admin_removes_someones_shift(people):
    daan, d_client = people["daan"]
    noor, n_client = people["noor"]
    _, a = admin_client()
    listing = post_offer(d_client)
    n_client.post(f"/listings/{listing.id}/react")
    assert "Weghalen (beheer)" in a.get("/aangeboden").text
    assert "Weghalen (beheer)" not in n_client.get("/aangeboden").text
    a.post(f"/beheer/listings/{listing.id}/delete")
    with SessionLocal() as s:
        assert s.get(Listing, listing.id).status == ListingStatus.REMOVED
    assert any("beheerder heeft je dienst" in t for t in notifications_for(daan))
    assert any("weggehaald" in t for t in notifications_for(noor))
    assert n_client.post(f"/beheer/listings/{listing.id}/delete").status_code == 403


def _venue(a, **extra):
    """Post the Beheer editor the way the browser does: one block per zaal, keyed."""
    data = {
        "hall_key": ["1", "2", "n"],
        "hall": ["Grote Zaal", "Kleine Zaal", ""],
        "places_1": ["Bach", "Bordes", ""],
        "places_2": ["Felix", "Bordes"],
        "places_n": [""],
        "places_all": ["Overig", ""],
        "ochtend_start": "09:55",
        "ochtend_end": "12:30",
        "middag_start": "13:10",
        "middag_end": "17:30",
        "avond_start": "19:10",
        "avond_end": "22:30",
    }
    data.update(extra)
    return a.post("/beheer/zalen", data=data, follow_redirects=True)


def test_admin_edits_zalen_werkplekken_and_times(people):
    _, s_client = people["sanne"]
    _, a = admin_client()
    r = _venue(a)
    assert "Zalen, werkplekken en tijden opgeslagen" in r.text
    with SessionLocal() as db:
        assert appdata.get_list(db, "halls") == ["Grote Zaal", "Kleine Zaal"]  # blank one dropped
        assert appdata.get_value(db, "workplaces") == (
            "Bach | Grote Zaal\nBordes | Grote Zaal, Kleine Zaal\nFelix | Kleine Zaal\nOverig"
        )
        assert appdata.daypart_times(db)["avond"] == ("19:10", "22:30")
    page = s_client.get("/plaatsen").text
    assert ">Grote Zaal</option>" in page and ">Bach</option>" in page
    assert s_client.post("/beheer/zalen", data={"hall": "x"}).status_code == 403


def test_beheer_shows_werkplekken_as_pills_and_saving_again_changes_nothing():
    _, a = admin_client()
    _venue(a)
    page = a.get("/beheer/zalen").text
    assert 'class="chip"' in page
    assert 'name="places_1" value="Bach"' in page and 'name="places_1" value="Bordes"' in page
    assert 'name="places_2" value="Felix"' in page and 'name="places_all" value="Overig"' in page
    assert 'name="hall" value="Grote Zaal"' in page
    assert 'name="avond_start" value="19:10"' in page

    with SessionLocal() as db:
        before = appdata.get_value(db, "workplaces")
    # post back exactly what the page holds: nothing may change
    _venue(
        a,
        hall_key=["1", "2"],
        hall=["Grote Zaal", "Kleine Zaal"],
        places_1=["Bach", "Bordes"],
        places_2=["Bordes", "Felix"],
    )
    with SessionLocal() as db:
        assert appdata.get_value(db, "workplaces") == before


def test_renaming_a_zaal_keeps_its_werkplekken():
    _, a = admin_client()
    _venue(a)
    _venue(a, hall=["Hoofdzaal", "Kleine Zaal", ""])
    with SessionLocal() as db:
        assert appdata.get_list(db, "halls") == ["Hoofdzaal", "Kleine Zaal"]
        assert appdata.get_value(db, "workplaces") == (
            "Bach | Hoofdzaal\nBordes | Hoofdzaal, Kleine Zaal\nFelix | Kleine Zaal\nOverig"
        )
    # taking a zaal out (its block is gone from the form) takes its own werkplekken with it
    _venue(a, hall_key=["2"], hall=["Kleine Zaal"])
    with SessionLocal() as db:
        assert appdata.get_list(db, "halls") == ["Kleine Zaal"]
        assert (
            appdata.get_value(db, "workplaces")
            == "Felix | Kleine Zaal\nBordes | Kleine Zaal\nOverig"
        )


def test_bad_time_keeps_the_default_for_that_dagdeel():
    _, a = admin_client()
    _venue(a, avond_start="", avond_end="22:30")
    with SessionLocal() as db:
        assert appdata.daypart_times(db)["avond"] == appdata.DEFAULT_DAYPART_TIMES["avond"]
        assert appdata.daypart_times(db)["middag"] == ("13:10", "17:30")


def test_old_invite_links_can_be_cleared():
    _, a = admin_client()
    new_link(a, label="Blijft", role="member", max_uses="", valid_days="")
    new_link(a, label="Ingetrokken", role="member", max_uses="", valid_days="")
    new_link(a, label="Verlopen", role="member", max_uses="", valid_days="1")
    new_link(a, label="Vol", role="member", max_uses="1", valid_days="")
    with SessionLocal() as s:
        by_label = {lk.label: lk for lk in s.scalars(select(InviteLink))}
        by_label["Ingetrokken"].revoked_at = utcnow()
        by_label["Verlopen"].expires_at = utcnow() - timedelta(minutes=1)
        by_label["Vol"].uses = 1
        s.commit()
    page = a.get("/beheer/uitnodigen").text
    assert "Oude links wissen (3)" in page

    r = a.post("/beheer/links/opruimen", follow_redirects=True)
    assert "3 oude links gewist" in r.text
    page = a.get("/beheer/uitnodigen").text
    assert "Oude links wissen" not in page and "Blijft" in page and "Ingetrokken" not in page
    with SessionLocal() as s:
        assert {lk.label for lk in s.scalars(select(InviteLink))} >= {"Blijft"}
        assert s.scalars(select(InviteLink).where(InviteLink.is_main.is_(True))).first()
    _, member = admin_client("Tweede Admin")
    member_user = make_user("Gewoon Lid")
    assert login(TestClient(app), member_user).post("/beheer/links/opruimen").status_code == 403


def test_member_list_says_whether_there_is_an_email_but_not_which():
    make_user("Lotte Visser")
    with SessionLocal() as s:
        s.add(User(name="Daan Bakker"))
        s.commit()
    _, a = admin_client()
    listed = a.get("/beheer/leden").text.split('id="leden"')[1].split("</section>")[0]
    lotte = listed.split("<b>Lotte Visser</b>")[1].split("</details>")[0]
    daan = listed.split("<b>Daan Bakker</b>")[1].split("</details>")[0]
    assert "e-mail geverifieerd" in lotte and "geen e-mail" in daan
    assert "@" not in listed


def test_the_member_query_does_not_fetch_addresses():
    make_user("Lotte Visser")
    seen = []

    def record(conn, cursor, statement, *args):
        seen.append(statement.split(" FROM ")[0])

    event.listen(engine, "before_cursor_execute", record)
    try:
        with SessionLocal() as s:
            [(lotte, has_email)] = members.all_members(s)
            assert has_email is True
            with pytest.raises(InvalidRequestError):
                _ = lotte.email
    finally:
        event.remove(engine, "before_cursor_execute", record)
    assert len(seen) == 1 and seen[0].count("users.email ") == 1  # only "email IS NOT NULL"
    assert "users.email IS NOT NULL" in seen[0]


def test_admin_opening_a_members_login_link_does_not_see_the_address():
    lotte = make_user("Lotte Visser")
    _, a = admin_client()
    page = a.post(f"/beheer/users/{lotte.id}/link").text
    path = page.split('id="userlink" value="http://testserver')[1].split('"')[0]
    a.post(path)
    page = a.get("/account").text
    assert "Lotte Visser" in page and "l•••@v•••.nl" in page
    assert "lotte.visser@voorbeeld.nl" not in page


def test_the_overview_links_to_every_part_and_shows_where_it_stands(people):
    _, a = admin_client()
    _venue(a)
    new_link(a, label="Nieuwe lichting", role="member", max_uses="", valid_days="")
    page = a.get("/beheer").text
    for part in ("leden", "uitnodigen", "mail", "soorten", "zalen"):
        assert f'href="/beheer/{part}"' in page
        assert a.get(f"/beheer/{part}").status_code == 200
    assert "4 leden, 1 beheerder" in page
    assert "1 link werkt nog" in page
    assert "2 zalen, 4 werkplekken" in page  # Bordes is in both zalen and counts once
    assert 'id="mainlink"' in page


def test_searching_members_ignores_capitals_and_accents():
    for name in ("Zoë Willems", "Daan Bakker", "Daan Smit"):
        make_user(name)
    _, a = admin_client()

    def found(q):
        page = a.get("/beheer/leden", params={"q": q}).text
        return [n for n in ("Zoë Willems", "Daan Bakker", "Daan Smit") if f"<b>{n}</b>" in page]

    assert found("zoe") == ["Zoë Willems"]
    assert found("DAAN") == ["Daan Bakker", "Daan Smit"]
    assert found("smit daan") == ["Daan Smit"]
    assert len(found("")) == 3
    page = a.get("/beheer/leden", params={"q": "<b>x"}).text
    assert "Niemand gevonden" in page and "<b>x" not in page


def test_a_login_link_shows_once_inside_the_members_own_line():
    lotte = make_user("Lotte Visser")
    _, a = admin_client()
    r = a.post(f"/beheer/users/{lotte.id}/link", follow_redirects=False)
    assert r.headers["location"] == f"/beheer/leden#lid-{lotte.id}"
    assert "userlink" not in a.get("/beheer").text  # another page doesn't use it up
    page = a.get("/beheer/leden").text
    row = page.split(f'<details id="lid-{lotte.id}" open>')[1].split("</details>")[0]
    assert 'id="userlink"' in row
    assert "userlink" not in a.get("/beheer/leden").text
