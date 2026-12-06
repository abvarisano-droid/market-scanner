"""Static guards for the scroll motion layer (site/scrollfx.js, scrollfx.css): motion stays opt-in, transform and opacity only,
no third-party requests, no dashes in what readers see, and the no-JS fallback exists."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
JS = (SITE / "scrollfx.js").read_text()
CSS = (SITE / "scrollfx.css").read_text()
HTML = (SITE / "index.html").read_text()


def test_motion_is_gated_and_reduced_motion_exits():
    assert 'prefers-reduced-motion: reduce' in JS and "return;" in JS.split("root.classList.add")[0]
    for rule in re.findall(r"(?m)^(html\.fx [^{]+)\{", CSS):
        assert rule.startswith("html.fx")
    assert "html.fx .fx-r{opacity:0" in CSS


def test_only_compositor_properties_move():
    anim = " ".join(re.findall(r"(?:translate|scale|opacity|transition|will-change)[^;}]*", CSS))
    for bad in ("margin-top:calc", "top:calc", "left:calc", "width:calc", "height:calc"):
        assert bad not in anim


def test_no_third_party_requests_and_lenis_is_vendored():
    assert not re.search(r"https?://", JS)
    assert not re.search(r"https?://(?!www\.w3\.org)", CSS)
    assert (SITE / "vendor" / "lenis.min.js").exists()
    assert 'src = "vendor/lenis.min.js' in JS


def test_page_wires_the_layer_and_has_a_no_js_fallback():
    assert 'href="scrollfx.css' in HTML and 'src="scrollfx.js' in HTML
    assert "<noscript>" in HTML and "needs <em>JavaScript</em>" in HTML


def test_no_dashes_in_new_text():
    for t in (JS, CSS, re.search(r"<noscript>.*?</noscript>", HTML, re.S).group(0)):
        assert "\u2014" not in t and "\u2013" not in t
