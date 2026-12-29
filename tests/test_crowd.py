"""Many requests at the same moment in one app process (main.py, WaitForAConnection)."""

import asyncio
import time

import httpx
from fastapi.testclient import TestClient

from app.main import app
from tests.conftest import login, make_user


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
