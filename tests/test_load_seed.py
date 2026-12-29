"""scripts/seed_load.py: test users for the load test, and its refusal to touch the live app."""

import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings
from app.db import SessionLocal
from app.main import app
from app.models import Listing, User
from scripts import seed_load
from tests.conftest import make_user


def test_refuses_without_the_flag_or_on_the_live_app():
    with pytest.raises(SystemExit, match="this-is-a-test-database"):
        seed_load.main(["--out", "-"])
    live = Settings(base_url="https://ruilingen.app", session_secret="x" * 32, dev_mode=False)
    with pytest.raises(SystemExit, match="Refusing"):
        seed_load.refuse_unless_test(live, confirmed=True)
    labelled_live = live.model_copy(update={"environment_label": "Test"})
    with pytest.raises(SystemExit, match="Refusing"):
        seed_load.refuse_unless_test(labelled_live, confirmed=True)
    unlabelled = Settings(
        base_url="https://test.ruilingen.app", session_secret="x" * 32, dev_mode=False
    )
    with pytest.raises(SystemExit, match="Refusing"):
        seed_load.refuse_unless_test(unlabelled, confirmed=True)
    test_copy = unlabelled.model_copy(update={"environment_label": "Testomgeving"})
    seed_load.refuse_unless_test(test_copy, confirmed=True)  # allowed


def test_seeds_users_whose_tokens_log_in_and_reseeding_starts_over(tmp_path, capsys):
    real = make_user("Sanne de Vries")
    out = tmp_path / "users.json"
    args = ["--this-is-a-test-database", "--users", "6", "--rush", "4", "--out", str(out)]
    seed_load.main(args)
    seed_load.main(args)  # a second run replaces the first one's users and shifts
    data = json.loads(out.read_text())

    assert [u["name"] for u in data["users"]] == [f"Load {i:02d}" for i in range(1, 7)]
    with SessionLocal() as s:
        assert s.scalar(select(func.count(User.id))) == 7
        assert s.scalar(select(func.count(Listing.id))) == 6 * 3 + 4
    client = TestClient(app)
    r = client.post(f"/login/{data['users'][0]['token']}", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/aangeboden"
    assert "Load 01" in client.get("/account").text

    seed_load.main(["--this-is-a-test-database", "--remove"])
    with SessionLocal() as s:
        assert list(s.scalars(select(User.id))) == [real.id]
        assert s.scalar(select(func.count(Listing.id))) == 0


def test_check_notices_a_roster_drop_shift_that_was_saved_twice(tmp_path, capsys):
    args = ["--this-is-a-test-database", "--users", "2", "--rush", "1"]
    seed_load.main([*args, "--out", str(tmp_path / "users.json")])
    with SessionLocal() as s:
        first, second = s.scalars(select(Listing).limit(2))
        first.note = "Roosterdrop Load 01 #1"
        second.note = "Roosterdrop Load 01 #2"
        s.commit()
        assert seed_load.check(s) == []
        assert "roster drop: 2 shifts saved" in capsys.readouterr().err
        second.note = first.note
        s.commit()
        assert seed_load.check(s) == ["1 roster drop shifts saved more than once"]
