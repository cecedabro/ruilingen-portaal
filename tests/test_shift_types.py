""" "Alle diensten": choosing every ordinary type at once, and how that's shown."""

import re
from datetime import timedelta

from app.db import SessionLocal
from app.models import Listing
from app.services import live, shift_types
from app.shifts import DEFAULT_TYPES, ShiftTypes
from tests.helpers import TODAY, admin_client, post_offer, reactions, shown

ORDINARY, ALL = list(DEFAULT_TYPES.ordinary), list(DEFAULT_TYPES.all)


def test_labels():
    labels = DEFAULT_TYPES.labels
    assert labels(["H", "HG"]) == (["H", "HG"], "")
    assert labels(["H", "R"]) == (["H", "R"], "")
    assert labels(ORDINARY) == (["alle diensten"], "behalve R en Inwerk")
    assert labels([*ORDINARY, "R"]) == (["alle diensten"], "behalve Inwerk")
    assert labels(ALL) == (["alle diensten"], "")
    assert labels(ORDINARY[1:]) == (ORDINARY[1:], "")
    assert ShiftTypes(("H",), ("R", "S", "T")).labels(["H"])[1] == "behalve R, S en T"
    assert ShiftTypes(("H",), ()).labels(["H"]) == (["alle diensten"], "")


def test_chosen():
    chosen = DEFAULT_TYPES.chosen
    assert chosen(["alle"]) == ORDINARY
    assert chosen(["alle", "R", "H", "nonsense"]) == [*ORDINARY, "R"]
    assert chosen(["nonsense"]) == []


def test_the_filter_goes_by_letter_or_by_word():
    filters = ShiftTypes(("HG", "BHV"), ("Inwerk",)).filters
    assert filters == {"H": "H · Horeca", "G": "G · Garderobe", "BHV": "BHV", "Inwerk": "Inwerk"}


def test_looking_for_all_shifts_shows_one_label(people):
    _, d = people["daan"]
    _, s = people["sanne"]
    day = (TODAY + timedelta(days=2)).isoformat()
    form = {"kind": "wanted", "day": day, "daypart": "avond"}
    d.post("/plaatsen", data={**form, "codes": ["alle", "R"]})
    page = s.get("/gezocht").text
    summary = page.split("<summary>")[-1].split("</summary>")[0]
    assert ">alle diensten</span>" in summary and ">behalve Inwerk</span>" in summary
    assert ">HG<" not in summary
    with SessionLocal() as db:
        assert db.get(Listing, 1).wanted_type_list == [*ORDINARY, "R"]
    # The choice survives an error in the form.
    page = d.post("/plaatsen", data={"kind": "wanted", "codes": ["alle"]}).text
    assert 'value="alle" data-all-types checked' in page


def test_the_switch_says_what_it_leaves_out(people):
    _, d = people["daan"]

    def shown(**form):
        page = d.post("/plaatsen", data={"kind": "wanted", **form}).text if form else None
        page = page or d.get("/plaatsen?soort=gezocht").text
        return re.search(r"data-without (hidden)?>([^<]*)<", page).groups()

    assert shown() == (None, "behalve R en Inwerk")
    assert shown(codes=["R"]) == (None, "behalve Inwerk")
    assert shown(codes=["alle", "R", "Inwerk"]) == ("hidden", "")


def test_all_shifts_as_what_you_want_back(people):
    _, d = people["daan"]
    listing = post_offer(d, mode="trade", want_types=["alle"])
    assert listing.want_text(DEFAULT_TYPES) == "alle diensten (behalve R en Inwerk)"


def _save(a, ordinary, special):
    return a.post("/beheer/soorten", data={"ordinary": ordinary, "special": special})


def test_admin_edits_the_types_and_the_forms_follow(people):
    _, d = people["daan"]
    _, a = admin_client()
    assert "12 soorten" in a.get("/beheer").text
    r = _save(a, ["H", " HG ", "h", "", "BHV"], ["R", "Stage"])
    assert "Soorten opgeslagen" in r.text
    with SessionLocal() as db:
        assert shift_types.load(db) == ShiftTypes(("H", "HG", "BHV"), ("R", "Stage"))
    page = d.get("/plaatsen").text
    assert 'name="code" value="BHV"' in page and 'name="code" value="CGH"' not in page
    assert 'name="codes" value="Stage"' in page
    assert '<option value="BHV"' in d.get("/aangeboden").text
    post_offer(d, code="BHV", note="nieuw")
    post_offer(d, code="H", note="bar")
    assert shown(d, "?soort=BHV") == {"nieuw"} and shown(d, "?soort=H") == {"bar"}
    day = (TODAY + timedelta(days=2)).isoformat()
    refused = d.post("/plaatsen", data={"kind": "wanted", "day": day, "codes": ["CGH"]})
    assert "Kies minstens" in refused.text
    assert d.post("/beheer/soorten", data={"ordinary": ["H"]}).status_code == 403
    assert d.get("/beheer/soorten").status_code == 403


def test_types_that_cannot_be_saved_say_why_and_keep_what_was_typed(people):
    _, a = admin_client()
    for ordinary, special, why in [
        ([], ["R"], "minstens één gewone soort"),
        (["Champagnebar"], [], "te lang"),
        (["H", "R"], ["r"], "allebei de groepen"),
        (["Alle"], [], "alle diensten"),
        ([f"Type{i:04}" for i in range(10)], [], "te veel soorten"),
    ]:
        r = _save(a, ordinary, special)
        assert r.status_code == 422 and why in r.text
        assert all(f'value="{name}"' in r.text for name in [*ordinary, *special])
    with SessionLocal() as db:
        assert shift_types.load(db) == DEFAULT_TYPES


def test_posts_for_all_shifts_follow_the_list_and_others_stay_as_they_are(people):
    _, d = people["daan"]
    _, s = people["sanne"]
    _, a = admin_client()
    day = (TODAY + timedelta(days=2)).isoformat()
    for codes in (["alle", "R"], ["CGH"]):
        d.post("/plaatsen", data={"kind": "wanted", "day": day, "daypart": "avond", "codes": codes})
    swap = post_offer(d, code="CGH", mode="trade", want_types=["alle"])
    before = {c[0]: c[1] for c in s.get("/live/gezocht").json()["cards"]}

    _save(a, ["H", "HG", "Nieuw"], ["R", "Inwerk"])
    with SessionLocal() as db:
        types = shift_types.load(db)
        assert db.get(Listing, 1).wanted_type_list == ["H", "HG", "Nieuw", "R"]
        assert db.get(Listing, 2).wanted_type_list == ["CGH"]
        swap = db.get(Listing, swap.id)
        assert swap.shift_type == "CGH"
        assert swap.want_text(types) == "alle diensten (behalve R en Inwerk)"
    live.forget()
    after = {c[0]: c[1] for c in s.get("/live/gezocht").json()["cards"]}
    assert after["1"] != before["1"]  # open boards fetch the card again

    # A type that's gone from the list can still be given to whoever asked for it.
    s.post(
        "/listings/2/react",
        data={"offer_type": "CGH", "offer_start": "18:00", "offer_end": "23:00"},
    )
    assert [r.offer_type for r in reactions(2)] == ["CGH"]
