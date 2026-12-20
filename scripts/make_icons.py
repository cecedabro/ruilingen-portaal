"""Draw the app icons: the SVGs in app/static/ and the PNGs in app/static/icons/.

One-off tool, not part of the app: Pillow is not a project dependency. Re-run it only when an
icon changes, then commit what it writes:

    uv run --with pillow python scripts/make_icons.py

Variants (colour names only): teal (the default), rood, roze, and test (amber, always used by
the test copy). Per variant:
  icon[-variant].svg                          favicon and the picture in Profiel
  [variant-]icon-192.png, icon-512.png        rounded square on transparent (Android "any")
  [variant-]icon-maskable-512.png             full-bleed square, arrows inside the middle 80%
  [variant-]apple-touch-icon.png              180px full-bleed square (iOS rounds the corners
                                              itself and would fill transparent corners with black)
File names: teal has no prefix, the others are rood-, roze-, test-.
"""

from pathlib import Path

from PIL import Image, ImageDraw

STATIC = Path(__file__).resolve().parent.parent / "app/static"
OUT = STATIC / "icons"
SS = 4  # supersampling, for smooth edges

# name: (tile colour, arrow colour). The same names are in app/web/responses.py (ICON_CHOICES).
VARIANTS = {
    "teal": ("#0b6e7a", "#ffffff"),
    "rood": ("#8e1f35", "#ffffff"),
    "roze": ("#f9e1ea", "#a8506d"),
    "test": ("#e8a33d", "#3d2600"),
}

# The swap arrows on a 64 artboard: M15 24h31l-8-8 and M49 40H18l8 8, stroke 6, round.
PATH_D = "M15 24h31l-8-8M49 40H18l8 8"
STROKES = [[(15, 24), (46, 24), (38, 16)], [(49, 40), (18, 40), (26, 48)]]
STROKE = 6
RADIUS = 14  # corner radius of the rounded variant


def svg(tile: str, arrows: str) -> str:
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
        f'<rect width="64" height="64" rx="{RADIUS}" fill="{tile}"/>'
        f'<path d="{PATH_D}" fill="none" stroke="{arrows}" stroke-width="{STROKE}" '
        'stroke-linecap="round" stroke-linejoin="round"/></svg>\n'
    )


def draw(size: int, tile: str, arrows: str, rounded: bool) -> Image.Image:
    big = size * SS
    u = big / 64
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if rounded:
        d.rounded_rectangle((0, 0, big - 1, big - 1), radius=RADIUS * u, fill=tile)
    else:
        d.rectangle((0, 0, big, big), fill=tile)
    r = STROKE / 2 * u
    for line in STROKES:
        pts = [(x * u, y * u) for x, y in line]
        d.line(pts, fill=arrows, width=round(STROKE * u), joint="curve")
        for x, y in pts:  # round caps and joins
            d.ellipse((x - r, y - r, x + r, y + r), fill=arrows)
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    for name, (tile, arrows) in VARIANTS.items():
        file = "icon.svg" if name == "teal" else f"icon-{name}.svg"
        (STATIC / file).write_text(svg(tile, arrows))
        p = "" if name == "teal" else f"{name}-"
        draw(192, tile, arrows, True).save(OUT / f"{p}icon-192.png", optimize=True)
        draw(512, tile, arrows, True).save(OUT / f"{p}icon-512.png", optimize=True)
        draw(512, tile, arrows, False).save(OUT / f"{p}icon-maskable-512.png", optimize=True)
        draw(180, tile, arrows, False).save(OUT / f"{p}apple-touch-icon.png", optimize=True)


if __name__ == "__main__":
    main()
