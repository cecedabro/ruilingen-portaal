"""The home-screen app: manifest, icons and the tags in <head>. There is no service worker."""

import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "app/static/style.css").read_text()


@pytest.fixture
def client():
    return TestClient(app)  # nobody logged in


def label_env(monkeypatch, value):
    if value:
        monkeypatch.setenv("ENVIRONMENT_LABEL", value)
    else:
        monkeypatch.delenv("ENVIRONMENT_LABEL", raising=False)
    get_settings.cache_clear()


def test_manifest_is_public_and_complete(client):
    r = client.get("/manifest.webmanifest")  # no login: browsers fetch it without cookies
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/manifest+json")
    m = r.json()
    assert m["name"] == m["short_name"] == "Ruilingen"
    assert (m["start_url"], m["scope"], m["display"]) == ("/", "/", "standalone")
    assert m["background_color"] == "#f4f5f7" and m["theme_color"] == "#1f2a37"
    sizes = {(i["sizes"], i.get("purpose", "any")) for i in m["icons"]}
    assert sizes == {("192x192", "any"), ("512x512", "any"), ("512x512", "maskable")}
    for icon in m["icons"]:  # every icon exists and is served as a PNG
        got = client.get(icon["src"])
        assert got.status_code == 200 and got.headers["content-type"] == "image/png"
        assert "/static/icons/test-" not in icon["src"]


def test_test_copy_has_its_own_name_and_amber_icons(client, monkeypatch):
    label_env(monkeypatch, "Testomgeving")
    try:
        m = client.get("/manifest.webmanifest").json()
        assert m["name"] == m["short_name"] == "Ruilingen test"
        assert all("/static/icons/test-" in i["src"] for i in m["icons"])
        for icon in m["icons"]:
            assert client.get(icon["src"]).status_code == 200
        page = client.get("/login").text
        assert 'apple-mobile-web-app-title" content="Ruilingen test"' in page
        assert "/static/icons/test-apple-touch-icon.png" in page
    finally:
        label_env(monkeypatch, None)


def test_head_tags(people):
    _, c = people["sanne"]
    page = c.get("/aangeboden").text
    for tag in (
        '<link rel="manifest" href="/manifest.webmanifest">',
        '<meta name="mobile-web-app-capable" content="yes">',
        '<meta name="apple-mobile-web-app-capable" content="yes">',
        '<meta name="apple-mobile-web-app-title" content="Ruilingen">',
        '<meta name="apple-mobile-web-app-status-bar-style"',
    ):
        assert tag in page
    assert re.search(
        r'<link rel="apple-touch-icon" href="/static/icons/apple-touch-icon\.png\?v=', page
    )
    assert '<meta name="theme-color" content="#1f2a37">' in page
    assert "icons/test-" not in page


def test_theme_color_follows_the_stored_theme_and_the_stylesheet(people):
    _, c = people["sanne"]
    seen = {}
    for theme in ("light", "dark", "roze"):
        seen[theme] = re.search(r'name="theme-color" content="(#\w+)"', c.get("/aangeboden").text)[
            1
        ]
        c.post("/theme", data={"next": "/"})  # light -> dark -> roze -> light
    assert len(set(seen.values())) == 3
    # The header colour of each theme in style.css is the one the server announces.
    blocks = {
        "light": re.search(r":root\{(.*?)\n\}", CSS, re.S)[1],
        "dark": re.search(r'\[data-theme="dark"\]\{(.*?)\n\}', CSS, re.S)[1],
        "roze": re.search(r'\[data-theme="roze"\]\{(.*?)\n\}', CSS, re.S)[1],
    }
    for theme, block in blocks.items():
        assert re.search(r"--nav:(#\w+)", block)[1] == seen[theme]


def test_no_service_worker():
    # Deliberate: a release must reach everyone at once (docs/architecture.md, Frontend).
    assert not list((ROOT / "app/static").rglob("*sw*.js"))
    assert "serviceWorker" not in (ROOT / "app/static/app.js").read_text()


# ---- the app icon each colleague can choose (cookie `icon`, per device)


def icon_srcs(manifest):
    return {i["src"].split("?")[0] for i in manifest["icons"]}


def test_manifest_icon_comes_from_the_url(client):
    teal = {f"/static/icons/{n}.png" for n in ("icon-192", "icon-512", "icon-maskable-512")}
    rood = {f"/static/icons/rood-{n}.png" for n in ("icon-192", "icon-512", "icon-maskable-512")}
    assert icon_srcs(client.get("/manifest.webmanifest?icon=rood").json()) == rood
    assert icon_srcs(client.get("/manifest.webmanifest").json()) == teal
    assert icon_srcs(client.get("/manifest.webmanifest?icon=paars").json()) == teal
    m = client.get("/manifest.webmanifest?icon=roze").json()
    assert m["id"] == "/" and all(client.get(i["src"]).status_code == 200 for i in m["icons"])


def test_test_copy_is_always_amber(people, monkeypatch):
    _, c = people["sanne"]
    c.cookies.set("icon", "roze")
    label_env(monkeypatch, "Testomgeving")
    try:
        for url in ("/aangeboden", "/account", "/help"):
            page = c.get(url).text
            assert "/static/icons/test-apple-touch-icon.png" in page
            assert 'rel="icon" href="/static/icon-test.svg' in page
            assert 'rel="manifest" href="/manifest.webmanifest"' in page
        m = c.get("/manifest.webmanifest?icon=rood").json()
        assert all("/static/icons/test-" in i["src"] for i in m["icons"])
    finally:
        label_env(monkeypatch, None)


def test_saving_the_icon_sets_the_cookie_and_the_head_tags_follow(people):
    _, c = people["sanne"]
    page = c.get("/aangeboden").text  # default: teal
    assert 'rel="icon" href="/static/icon.svg?v=' in page
    assert 'href="/manifest.webmanifest"' in page
    r = c.post(
        "/account/voorkeuren",
        data={"keep_deals": "0", "keep_read": "1", "start_page": "aangeboden", "icon": "roze"},
        follow_redirects=False,
    )
    assert "icon=roze" in r.headers["set-cookie"]
    page = c.get("/aangeboden").text
    assert "/static/icons/roze-apple-touch-icon.png?v=" in page
    assert 'rel="icon" href="/static/icon-roze.svg?v=' in page
    assert 'rel="manifest" href="/manifest.webmanifest?icon=roze"' in page


def test_unknown_icon_is_ignored(people):
    _, c = people["sanne"]
    r = c.post(
        "/account/voorkeuren",
        data={"keep_deals": "0", "keep_read": "1", "start_page": "aangeboden", "icon": "paars"},
        follow_redirects=False,
    )
    assert "icon=" not in r.headers.get("set-cookie", "")
    c.cookies.set("icon", "paars")  # a hand-edited cookie means teal
    assert "/static/icons/apple-touch-icon.png" in c.get("/aangeboden").text


def test_profiel_shows_the_picker(people):
    _, c = people["sanne"]
    page = c.get("/account").text
    assert "App-icoon" in page
    assert page.count('name="icon"') == 3
    assert "Staat de app al op je beginscherm? Haal hem eraf en zet hem er opnieuw op." in page
    assert '<input type="radio" name="icon" value="teal" checked>' in page
    c.cookies.set("icon", "rood")
    assert '<input type="radio" name="icon" value="rood" checked>' in c.get("/account").text
