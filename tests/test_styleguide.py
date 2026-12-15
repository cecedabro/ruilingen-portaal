"""All styling lives in app/static/style.css, and docs/styleguide.html shows all of it.

These checks keep the two in step: a class in the stylesheet must appear in the style guide,
a class used by a template must exist in the stylesheet (or be a known JavaScript/CSS hook),
and nothing styles itself inline.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CSS = ROOT / "app/static/style.css"
GUIDE = ROOT / "docs/styleguide.html"
TEMPLATES = sorted((ROOT / "app/templates").glob("*.html"))

# Classes that only switch things on or off (set by app.js or by a form value), not looks.
HOOKS = {"js", "nojs", "noscript-only"}
HOOK_PREFIXES = ("only-",)


def _no_comments(text: str, pattern: str) -> str:
    return re.sub(pattern, "", text, flags=re.S)


def css_classes() -> set[str]:
    css = _no_comments(CSS.read_text(), r"/\*.*?\*/")
    css = re.sub(r"\d\.\d", "", css)  # 1.45, .5s: numbers, not classes
    return set(re.findall(r"\.([a-zA-Z][\w-]*)", css))


def html_classes(text: str) -> set[str]:
    found: set[str] = set()
    for value in re.findall(r'class="([^"]*)"', text):
        # A class switched on by Jinja, e.g. {{ 'past' if … }} or {{ 'wait' if n else 'idle' }}
        for expr in re.findall(r"\{\{(.*?)\}\}", value):
            expr = re.sub(r"[!=]=\s*'[^']*'", "", expr)  # l.mode == 'both' is a test, not a class
            found |= {w for q in re.findall(r"'([^']*)'", expr) for w in q.split()}
        value = re.sub(r"\{\{.*?\}\}|\{%.*?%\}", " ", value)
        found |= set(value.split())
    return found


def is_hook(name: str) -> bool:
    return name in HOOKS or name.startswith(HOOK_PREFIXES)


def test_every_stylesheet_class_is_in_the_style_guide():
    guide = html_classes(GUIDE.read_text())
    missing = sorted(c for c in css_classes() - guide if not is_hook(c))
    assert not missing, f"add these to docs/styleguide.html: {missing}"


def test_templates_only_use_classes_from_the_stylesheet():
    css = css_classes()
    for path in TEMPLATES:
        unknown = sorted(c for c in html_classes(path.read_text()) - css if not is_hook(c))
        assert not unknown, f"{path.name} uses classes that style.css doesn't define: {unknown}"


def test_no_inline_styling():
    for path in [*TEMPLATES, GUIDE]:
        text = _no_comments(path.read_text(), r"<!--.*?-->|\{#.*?#\}")
        assert not re.search(r"\sstyle\s*=", text), f"{path.name} has a style= attribute"
        assert "<style" not in text, f"{path.name} has a <style> block"
    js = (ROOT / "app/static/app.js").read_text()
    assert not re.search(r"\.style\.|setAttribute\(\s*['\"]style", js), "app.js sets styles"
