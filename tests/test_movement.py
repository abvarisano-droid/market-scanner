"""One movement: a pressed ticker becomes the stock page's head. Only where View Transitions exist, never with
reduced motion; the stock page's heading takes focus. Behaviour was checked in a browser (keyboard, axe)."""
from pathlib import Path

SITE = Path(__file__).resolve().parents[1] / "site"


def test_the_movement_is_guarded_and_the_heading_takes_focus():
    js = (SITE / "a11y.js").read_text()
    assert "!document.startViewTransition" in js and '"(prefers-reduced-motion: reduce)").matches) return draw()' in js
    assert 'app.querySelector("h1"), el = head || app' in js
    assert "MOVE(route, e); else route()" in (SITE / "app.js").read_text()
    assert 'class=\\"tkhead\\"' in (SITE / "v5.js").read_text()
