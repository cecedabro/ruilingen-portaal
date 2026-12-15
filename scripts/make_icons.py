"""Draw the home-screen icons (PNG) from the colours in app/static/icon.svg and icon-test.svg.

One-off tool, not part of the app: Pillow is not a project dependency. Re-run it only when the
icon changes, then commit the PNGs it writes to app/static/icons/:

    uv run --with pillow python scripts/make_icons.py

Per variant (live, and test-* in amber for the test copy):
  icon-192.png, icon-512.png   rounded square on transparent (Android "any")
  icon-maskable-512.png        full-bleed square, glyph inside the safe zone (Android "maskable")
  apple-touch-icon.png         180px full-bleed square (iOS rounds the corners itself and
                               would fill transparent corners with black)
"""

import re
from pathlib import Path

from PIL import Image, ImageDraw

STATIC = Path(__file__).resolve().parent.parent / "app/static"
OUT = STATIC / "icons"
SS = 4  # supersampling, for smooth edges

# The glyph from icon.svg (64x64 box): two arrows, stroke 5, round caps and joins.
STROKES = [[(18, 24), (42, 24), (36, 18)], [(46, 40), (22, 40), (28, 46)]]
STROKE = 5
RADIUS = 14  # corner radius of the rounded variant, in the 64 box


def colour(svg: str) -> str:
    return re.search(r'<rect[^>]*fill="(#[0-9a-fA-F]{6})"', (STATIC / svg).read_text()).group(1)


def draw(size: int, fill: str, rounded: bool) -> Image.Image:
    big = size * SS
    u = big / 64
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if rounded:
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=RADIUS * u, fill=fill)
    else:
        d.rectangle((0, 0, big, big), fill=fill)
    r = STROKE / 2 * u
    for line in STROKES:
        pts = [(x * u, y * u) for x, y in line]
        d.line(pts, fill="#ffffff", width=round(STROKE * u), joint="curve")
        for x, y in pts:  # round caps and joins
            d.ellipse((x - r, y - r, x + r, y + r), fill="#ffffff")
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for prefix, svg in (("", "icon.svg"), ("test-", "icon-test.svg")):
        fill = colour(svg)
        draw(192, fill, True).save(OUT / f"{prefix}icon-192.png", optimize=True)
        draw(512, fill, True).save(OUT / f"{prefix}icon-512.png", optimize=True)
        draw(512, fill, False).save(OUT / f"{prefix}icon-maskable-512.png", optimize=True)
        draw(180, fill, False).save(OUT / f"{prefix}apple-touch-icon.png", optimize=True)


if __name__ == "__main__":
    main()
