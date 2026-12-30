"""What happens around a deploy, when two releases run side by side and old pages are still open."""

import re

from app.web.responses import running_version


def test_only_this_releases_files_are_cached_forever(people):
    _, d = people["daan"]
    page = d.get("/aangeboden").text
    version = running_version()
    assert f'/assets/{version}/app.js"' in page and f'/assets/{version}/style.css"' in page

    def cached(url):
        return "immutable" in d.get(url).headers["cache-control"]

    for url in re.findall(r'(?:href|src)="(/(?:assets|static)/[^"]+)"', page):
        assert d.get(url).status_code == 200 and cached(url), url
    # Asked for by a page of the other release: answered, but not kept.
    assert d.get("/assets/0000000000/style.css").status_code == 200
    for url in ["/assets/0000000000/style.css", "/static/style.css?v=0000000000"]:
        assert not cached(url), url
    assert not cached(f"/assets/{version}/bestaat-niet.css")


def test_a_page_left_open_since_before_a_deploy_loads_in_full(people):
    _, d = people["daan"]
    fetch = {"Sec-Fetch-Dest": "empty"}
    assert d.get("/mijn", headers=fetch).status_code == 409  # 0.18.0 and older send no version
    assert d.get("/mijn", headers={**fetch, "X-App-Version": "0000000000"}).status_code == 409
    assert d.get("/mijn", headers={**fetch, "X-App-Version": running_version()}).status_code == 200
    assert d.get("/mijn", headers={"Sec-Fetch-Dest": "document"}).status_code == 200
    assert d.get("/live/meldingen", headers=fetch).status_code == 200
