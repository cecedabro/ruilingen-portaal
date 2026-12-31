"""Make the login guide on the help page: app/static/handleiding-inloggen.pdf.

One-off tool, not part of the app: Playwright is not a project dependency. It walks through a
running local copy with an empty database, takes the pictures and prints the pages. Re-run it
when the login screens or Profiel change, look at the result, then commit it:

    python -m app.cli join-link            # the copy runs with MAIL_BACKEND=console, DEV_MODE=true
    uv run --no-project --with playwright python scripts/login_guide.py <join-link>

(`uv run --no-project --with playwright playwright install chromium` once, for the browser.)
The names and addresses in the pictures are made up.
"""

import base64
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent.parent / "app/static/handleiding-inloggen.pdf"
NAME, MAIL, SITE = "Simon", "simon@voorbeeld.nl", "https://ruilingen.app"
W, H = 375, 560  # the part of the screen that ends up in the guide

CSS = """
@page{size:A4;margin:0}*{box-sizing:border-box}
body{margin:0;font:13pt/1.45 system-ui,-apple-system,sans-serif;color:#16191d}
section{width:210mm;height:297mm;padding:14mm 15mm 12mm;page-break-after:always;display:flex;
  flex-direction:column}
section:last-child{page-break-after:auto}
.top{background:#1f2a37;color:#fff;margin:-14mm -15mm 7mm;padding:10mm 15mm 8mm}
.top p{margin:0;font-size:13.5pt;opacity:.85}
h1{font-size:28pt;line-height:1.2;margin:0 0 2mm}
h2{font-size:23pt;line-height:1.2;margin:0 0 2.5mm}
.lead{margin:0 0 6mm;color:#3b424b}
.row{display:grid;grid-template-columns:repeat(3,1fr);gap:6mm}
.phone{position:relative;aspect-ratio:375/560;overflow:hidden;border:1.2mm solid #1f2a37;
  border-radius:4mm;background:#f4f5f7}
.phone img{width:100%;display:block}
.ring{position:absolute;box-sizing:content-box;margin:-.8mm;border:.8mm solid #e8a33d;
  border-radius:2.4mm}
h3{font-size:14.5pt;line-height:1.2;margin:3.5mm 0 1mm;display:flex;gap:2mm;align-items:center}
h3 b{flex:none;background:#0b6e7a;color:#fff;width:7.5mm;height:7.5mm;border-radius:50%;
  display:grid;place-items:center;font-size:12.5pt}
.step p{margin:0;font-size:12pt;color:#3b424b}
.box{margin-top:6mm;padding:4mm 5mm;border-radius:3mm;background:#e2f1f2}
.box.warn{background:#fff6e5}
.box p{margin:0}.box p+p{margin-top:1.5mm}
table{border-collapse:collapse;width:100%;margin-top:5mm;font-size:12pt}
td,th{text-align:left;padding:2mm 3mm;border-bottom:.3mm solid #e2e5e9;vertical-align:top}
td:first-child{width:36%}
th{color:#68717c;font-weight:600}
footer{margin-top:auto;font-size:8.5pt;color:#68717c}
"""


def take_pictures(browser, join: str) -> dict[str, str]:
    """Every screen of the guide as a piece of HTML, with a ring around what to tap."""
    parts = urlsplit(join)
    base = f"{parts.scheme}://{parts.netloc}"
    shots: dict[str, str] = {}

    def phone():
        return browser.new_context(
            viewport={"width": W, "height": H},
            device_scale_factor=2,
            locale="nl-NL",
            is_mobile=True,
            has_touch=True,
            reduced_motion="reduce",
        ).new_page()

    def shot(page, name: str, tap: str, top: str = "") -> None:
        if top:
            page.evaluate(
                "s => window.scrollTo(0,"
                " document.querySelector(s).getBoundingClientRect().top + scrollY - 70)",
                top,
            )
        page.evaluate(
            """([local, site]) => {
              document.querySelectorAll("input").forEach(i => {
                if (i.value.startsWith(local)) i.value = i.value.replace(local, site); });
              if (document.activeElement) document.activeElement.blur();
            }""",
            [base, SITE],
        )
        page.wait_for_timeout(400)
        box = page.locator(tap).first.bounding_box()
        left, wide = (box["x"] - 5) / W * 100, (box["width"] + 10) / W * 100
        high, tall = (box["y"] - 5) / H * 100, (box["height"] + 10) / H * 100
        assert high >= 0 and high + tall <= 100, f"{name}: the button is outside the picture"
        png = base64.b64encode(page.screenshot()).decode()
        shots[name] = (
            f'<div class="phone"><img src="data:image/png;base64,{png}" alt="">'
            f'<i class="ring" style="left:{left}%;top:{high}%;width:{wide}%;height:{tall}%"></i>'
            "</div>"
        )

    first = phone()
    first.goto(join)
    first.fill("#name", NAME)
    shot(first, "join", "button:has-text('Meedoen')")
    first.click("button:has-text('Meedoen')")
    first.wait_for_url("**/aangeboden")
    shot(first, "board", "header a[href='/account']")
    first.goto(base + "/account")
    first.fill("#email-add", MAIL)
    shot(first, "email", "button:has-text('Toevoegen')", "#meldingen")
    first.click("button:has-text('Toevoegen')")
    first.wait_for_load_state()
    first.goto(base + re.search(r"/email/[\w-]+", first.content())[0])
    first.click("main button")
    first.wait_for_load_state()

    first.goto(base + "/account")
    first.click("#apparaat summary")
    shot(first, "device", "button:has-text('Link maken')", "#inloggen")
    first.click("button:has-text('Link maken')")
    first.wait_for_selector("#devlink")
    link = first.input_value("#devlink")
    shot(first, "link", "button[data-copy=devlink]", "#inloggen")

    second = phone()
    second.goto(link)
    shot(second, "open", "main button")

    third = phone()
    third.goto(join)
    third.fill("#name", NAME)
    third.click("button:has-text('Meedoen')")
    third.wait_for_selector(".flash.error")
    shot(third, "taken", ".flash a")
    third.click(".flash a")
    third.wait_for_url("**/login")
    third.fill("#login-email", MAIL)
    shot(third, "mail", "button:has-text('Mail me')")
    return shots


def pages(shots: dict[str, str]) -> str:
    def row(*steps) -> str:
        cells = [
            f'<div class="step">{shots[picture]}<h3><b>{n}</b>{title}</h3><p>{text}</p></div>'
            for n, (picture, title, text) in enumerate(steps, 1)
        ]
        return f'<div class="row">{"".join(cells)}</div>'

    foot = (
        "<footer>ruilingen.app · handleiding inloggen · de namen en adressen op de plaatjes"
        " zijn verzonnen</footer>"
    )
    first = row(
        (
            "join",
            "Vul je naam in",
            "Open de link uit de groepsapp, vul je voor- en achternaam in en tik op"
            " <b>Meedoen</b>.",
        ),
        ("board", "Open je Profiel", "Je bent binnen. Tik bovenaan op je naam."),
        (
            "email",
            "Voeg je mail toe",
            "Vul je e-mailadres in en tik op <b>Toevoegen</b>. Open daarna de link in de mail"
            " en tik op <b>Bevestigen</b>.",
        ),
    )
    device = row(
        (
            "device",
            "Maak een link",
            "Ga waar je nog ingelogd bent naar <b>Profiel</b>, tik op <b>Ander apparaat"
            " koppelen</b> en dan op <b>Link maken</b>.",
        ),
        ("link", "Kopieer de link", "Tik op <b>Kopiëren</b> en stuur de link naar jezelf."),
        (
            "open",
            "Open de link daar",
            "Open hem op het andere apparaat, in de browser die je wilt gebruiken, en tik op"
            " <b>Inloggen op dit apparaat</b>.",
        ),
    )
    lost = row(
        (
            "taken",
            "Log opnieuw in",
            "Tik op <b>Opnieuw inloggen</b>, of ga naar <b>ruilingen.app</b>. Maak geen tweede"
            " account met een andere naam.",
        ),
        (
            "mail",
            "Mail jezelf een link",
            "Vul het e-mailadres uit je Profiel in en tik op <b>Mail me een inloglink</b>.",
        ),
        (
            "open",
            "Open de link",
            "Tik op <b>Inloggen op dit apparaat</b>. De link werkt één keer, 20 minuten lang."
            " Geen mail? Kijk ook in je spam.",
        ),
    )
    body = f"""
<section><div class="top"><h1>Inloggen en een nieuw apparaat toevoegen</h1>
<p>Ruilingen werkt zonder wachtwoord. Je login zit in de browser waarin je je aanmeldt.</p></div>
<h2>De eerste keer</h2>
<p class="lead">Dit doe je maar één keer. Daarna blijf je in die browser ingelogd.</p>
{first}
<div class="box"><p><b>Waarom een e-mailadres?</b> Het hoeft niet, maar dan kun je jezelf altijd
een inloglink mailen. Zonder e-mailadres heb je een beheerder nodig als je nergens meer ingelogd
bent.</p></div>
<div class="box warn"><p><b>Gebruik je gewone browser,</b> zoals Safari of Chrome, en geen
privétabblad. In een privétabblad ben je je login weer kwijt als je het sluit.</p></div>
{foot}</section>
<section><h2>Je bent nog ergens ingelogd</h2>
<p class="lead">Zo voeg je een nieuwe telefoon, je laptop of een andere browser toe. Een
e-mailadres is niet nodig.</p>
{device}
<div class="box"><p>De link werkt <b>één keer</b>, <b>20 minuten</b> lang. Te laat? Maak gewoon een
nieuwe.</p><p>Je blijft op je oude apparaat ook ingelogd.</p></div>
<div class="box warn"><p><b>Deel je inloglink met niemand.</b> Wie hem opent, zit in jouw account.
De link uit de groepsapp mag wel gedeeld worden met collega's: daarmee maken zij een eigen
account.</p></div>
{foot}</section>
<section><h2>Je bent nergens meer ingelogd</h2>
<p class="lead">Zie je “Die naam is al in gebruik”? Je account bestaat nog. Je bent alleen in deze
browser niet ingelogd.</p>
{lost}
<div class="box warn"><p><b>Geen e-mailadres ingesteld?</b> Vraag een beheerder om een inloglink.
Die werkt één keer, 24 uur lang. Voeg daarna je e-mailadres toe in Profiel.</p></div>
<table><tr><th>Situatie</th><th>Wat je doet</th></tr>
<tr><td>Nog ergens ingelogd</td><td>Daar: Profiel → <b>Ander apparaat koppelen</b></td></tr>
<tr><td>Nergens, wel een e-mailadres</td><td>ruilingen.app → <b>Mail me een inloglink</b></td></tr>
<tr><td>Nergens, geen e-mailadres</td><td>Vraag een beheerder om een inloglink</td></tr>
<tr><td>Telefoon kwijt</td><td>Log ergens anders in en kies Profiel → <b>Overal uitloggen</b>. Dat
logt je ook daar uit: zet dus eerst je e-mailadres in Profiel.</td></tr></table>
{foot}</section>"""
    body = body.replace("e-mailadres", "e\u2011mailadres")  # never broken after the "e-"
    return (
        '<!doctype html><html lang="nl"><meta charset="utf-8">'
        "<title>Ruilingen: inloggen en een nieuw apparaat toevoegen</title>"
        f"<style>{CSS}</style>{body}</html>"
    )


if __name__ == "__main__":
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        html = pages(take_pictures(browser, sys.argv[1]))
        page = browser.new_page()
        page.set_content(html, wait_until="load")
        page.pdf(path=OUT, prefer_css_page_size=True, print_background=True)
        browser.close()
    print(OUT, f"{OUT.stat().st_size // 1024} kB")
