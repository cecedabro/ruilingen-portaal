from sqlalchemy import create_engine

from app import cli


def test_wait_for_db_returns_at_once_when_the_database_answers():
    assert cli.wait_for_db(5) == 0


def test_wait_for_db_gives_up_after_its_time(monkeypatch, capsys):
    unreachable = create_engine("postgresql+psycopg://x:y@127.0.0.1:1/none")
    monkeypatch.setattr(cli, "engine", unreachable)
    assert cli.wait_for_db(0.3, interval=0.1) == 1
    assert "database niet bereikbaar" in capsys.readouterr().err
