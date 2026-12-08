"""Static guards for the scroll motion layer (site/scrollfx.js, scrollfx.css): motion stays opt-in, transform and opacity only,
no third-party requests, no dashes in what readers see, and the no-JS fallback exists."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
JS = (SITE / "scrollfx.js").read_text(encoding="utf-8")
CSS = (SITE / "scrollfx.css").read_text(encoding="utf-8")
HTML = (SITE / "index.html").read_text(encoding="utf-8")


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


def test_dashes_full_range_banned_in_new_text():
    opener = re.search(r'<header class="lintro">.*?</header>', (SITE / "app.js").read_text(encoding="utf-8")).group(0)
    for t in (JS, CSS, re.search(r"<noscript>.*?</noscript>", HTML, re.S).group(0), opener):
        assert not re.search("[\u2010-\u2015]", t)


def test_opener_does_not_overstate_the_record():
    app = (SITE / "app.js").read_text(encoding="utf-8")
    assert "every call graded in public" not in app
    assert "grades every call against" not in app
    assert "graded in public against" not in app  # calls are graded only once their 5, 20 or 60 day window closes
    assert "Published the weekday after the close. Every Bullish and Bearish call is logged and graded against the S&amp;P 500 once its window closes." in app
    assert "f.universe.toLocaleString() + '</b> stocks, <b>' + nIdx" in app


def test_lenis_license_is_vendored():
    lic = (SITE / "vendor" / "LICENSE.lenis").read_text(encoding="utf-8")
    assert "MIT License" in lic and "Copyright (c) 2024 darkroom.engineering" in lic
    assert "Permission is hereby granted" in lic


def test_no_js_message_sits_in_a_main_landmark():
    ns = re.search(r"<noscript>(.*?)</noscript>", HTML, re.S).group(1)
    assert ns.startswith('<main class="nojs-main">') and "</section></main>" in ns


def test_touch_targets_do_not_pull_out_of_their_row():
    block = CSS[CSS.index("@media(pointer:coarse)"):]
    rule = re.search(r"a\.tk,a\.fig\{([^}]*)\}", block).group(1)
    assert "min-height:44px" in rule and "min-width:44px" in rule and "margin:0" in rule
    assert "margin:-" not in rule
    assert ".v5list li{min-height:44px" in block


def test_lenis_snaps_on_navigation_and_keys():
    assert 'addEventListener("hashchange", function () { snap(0); })' in JS
    assert "immediate: true, force: true" in JS
    for k in ('"Home"', '"End"'):
        assert k in JS
    app = (SITE / "app.js").read_text(encoding="utf-8")
    assert app.count("window.__lenis.scrollTo(0, { immediate: true, force: true })") == 2
