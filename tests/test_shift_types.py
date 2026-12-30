""" "Alle diensten": choosing every ordinary type at once, and how that's shown."""

from datetime import timedelta

from app.db import SessionLocal
from app.models import Listing
from app.shifts import ORDINARY_TYPES, SHIFT_TYPES, chosen_types, type_labels
from tests.helpers import TODAY, post_offer


def test_type_labels():
    assert type_labels(["H", "HG"]) == (["H", "HG"], "")
    assert type_labels(["H", "R"]) == (["H", "R"], "")
    assert type_labels(ORDINARY_TYPES) == (["alle diensten"], "behalve R en Inwerk")
    assert type_labels([*ORDINARY_TYPES, "R"]) == (["alle diensten"], "behalve Inwerk")
    assert type_labels(SHIFT_TYPES) == (["alle diensten"], "")
    assert type_labels(ORDINARY_TYPES[1:]) == (ORDINARY_TYPES[1:], "")


def test_chosen_types():
    assert chosen_types(["alle"]) == ORDINARY_TYPES
    with_r = [t for t in SHIFT_TYPES if t != "Inwerk"]
    assert chosen_types(["alle", "R", "H", "nonsense"]) == with_r
    assert chosen_types(["nonsense"]) == []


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
        assert db.get(Listing, 1).wanted_type_list == [t for t in SHIFT_TYPES if t != "Inwerk"]
    # The choice survives an error in the form.
    page = d.post("/plaatsen", data={"kind": "wanted", "codes": ["alle"]}).text
    assert 'value="alle" data-all-types checked' in page


def test_all_shifts_as_what_you_want_back(people):
    _, d = people["daan"]
    listing = post_offer(d, mode="trade", want_types=["alle"])
    assert listing.want_text == "alle diensten (behalve R en Inwerk)"
