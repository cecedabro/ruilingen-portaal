"""Many requests at the same moment in one app process (main.py, WaitForAConnection)."""

import asyncio
import time

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import mail
from app.db import MAX_CONNECTIONS, SessionLocal
from app.main import app
from app.models import Listing
from tests.conftest import login, make_user
from tests.helpers import offer


def test_a_crowd_does_not_lock_the_app_up():
    """A request keeps its database connection while it waits for a thread. Without a limit, a
    crowd held every connection while every thread waited for one: 30 seconds of nothing, then
    errors, and a failing /healthz made Kubernetes restart the pod."""
    cookies = dict(login(TestClient(app), make_user("Noor Bakker")).cookies)

    async def crowd():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver", cookies=cookies, timeout=60
        ) as client:
            pages = [client.get("/aangeboden") for _ in range(200)]
            health = [client.get("/healthz") for _ in range(3)]
            return await asyncio.gather(*pages, *health)

    started = time.monotonic()
    answers = asyncio.run(crowd())
    assert {r.status_code for r in answers} == {200}
    assert time.monotonic() - started < 20


def test_a_slow_mail_server_does_not_keep_others_waiting(monkeypatch):
    """Mail goes out after the response (BackgroundTasks). By then the request must have left
    the queue, or twelve reactions and a slow mail server would stall the whole pod."""
    owner = make_user("Noor Bakker")
    noor = login(TestClient(app), owner)
    offer(noor, 3, "HG")
    with SessionLocal() as s:
        listing_id = s.scalar(select(Listing.id))
    people = [login(TestClient(app), make_user(f"Collega {i}")) for i in range(MAX_CONNECTIONS)]
    mails = []

    def slow_send(*_a, **_kw):
        mails.append(1)
        time.sleep(2)

    monkeypatch.setattr(mail, "send", slow_send)

    async def react_and_look():
        transport = httpx.ASGITransport(app=app)

        def browser(client):
            return httpx.AsyncClient(
                transport=transport, base_url="http://testserver", cookies=dict(client.cookies)
            )

        reactions = [
            asyncio.create_task(browser(p).post(f"/listings/{listing_id}/react")) for p in people
        ]
        async with asyncio.timeout(20):
            while len(mails) < MAX_CONNECTIONS - 3:  # as many as fit in the queue at once
                await asyncio.sleep(0.02)
        started = time.monotonic()
        page = await browser(noor).get("/aangeboden")
        waited = time.monotonic() - started
        return page, waited, await asyncio.gather(*reactions)

    page, waited, reactions = asyncio.run(react_and_look())
    assert page.status_code == 200 and {r.status_code for r in reactions} == {303}
    assert waited < 1
