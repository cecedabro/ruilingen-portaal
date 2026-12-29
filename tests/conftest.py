import os

# Must be set before the app is imported: the engine is created at import time.
# The `ruilingen_test` database from docker-compose.yml (CI: the Postgres service container).
# Everything in it is deleted between tests, so never point this at a database you care about.
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL", "postgresql+psycopg://ruilingen:ruilingen@localhost:5432/ruilingen_test"
)
os.environ["BASE_URL"] = "http://testserver"
os.environ["MAIL_BACKEND"] = "console"
os.environ["DEV_MODE"] = "true"  # console mail only counts as enabled in dev mode
os.environ["PLANNING_EMAIL"] = "planning@voorbeeld.nl"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app import mail  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.services import live  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def schema():
    """The tables, made once per test run from app/models.py."""
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def fresh_db(schema):
    """Every test starts with empty tables and ids from 1 (much faster than recreating them)."""
    tables = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
    with engine.begin() as conn:
        conn.exec_driver_sql(f"TRUNCATE {tables} RESTART IDENTITY CASCADE")
    mail.outbox.clear()
    live.forget()
    yield


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


def make_user(name: str, **kw) -> User:
    with SessionLocal() as s:
        email = name.lower().replace(" ", ".") + "@voorbeeld.nl"
        user = User(name=name, email=email, **kw)
        s.add(user)
        s.commit()
        return user


def login(client: TestClient, user: User) -> TestClient:
    """Log a browser in as `user` with a one-time link (the way an admin would)."""
    from app.config import get_settings
    from app.services import logins

    with SessionLocal() as s:
        link = logins.make_link(s, get_settings(), s.get(User, user.id))
    path = link.removeprefix("http://testserver")
    r = client.post(path, data={"next": ""}, follow_redirects=False)
    assert r.status_code == 303
    mail.outbox.clear()
    return client


def join(client: TestClient, name: str) -> TestClient:
    from app.services import invites

    with SessionLocal() as s:
        code = invites.main_link(s).code
    r = client.post(f"/join/{code}", data={"name": name}, follow_redirects=False)
    assert r.status_code == 303, r.text
    return client


@pytest.fixture
def people():
    """Three logged-in colleagues, each with their own browser."""
    out = {}
    for name in ["Sanne de Vries", "Daan Bakker", "Noor Smit"]:
        user = make_user(name)
        out[name.split()[0].lower()] = (user, login(TestClient(app), user))
    return out
