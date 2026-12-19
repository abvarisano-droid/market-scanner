"""Unslop job 3 source checks: copy, data states, charts, JS colors (site/*.js, index.html, arb.html)."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"
JS = ("app.js", "v5.js", "kronos.js", "terminal.js", "trend.js", "arb.js", "range.js")


def read(name):
    return (SITE / name).read_text()


def test_one_not_advice_line_in_the_shell():
    html = read("index.html")
    body = html.split("<body>")[1]
    assert len(re.findall(r"not investment advice", body, re.I)) == 1
    assert "v8foot" not in html
    arb = read("arb.html").split("<body>")[1]
    assert len(re.findall(r"not investment advice", arb, re.I)) == 1


def test_no_eyebrow_that_repeats_the_heading():
    html = read("arb.html")
    assert "Merger arb desk</span>" not in html
    app = read("app.js")
    for eyebrow in ("Ticker lookup</span>", "How it works</span><h1", "Track record</span><h1", "Daily scan across", "Scan date &middot;"):
        assert eyebrow not in app, eyebrow
    assert "Stock | " not in read("v5.js")


def test_no_loading_text_only_skeletons():
    for name in JS:
        assert not re.search(r"Loading [^'\"]{0,40}", read(name).replace("/^Loading/", "")), name
    assert "Loading" not in read("index.html") and "Loading" not in read("arb.html")
    css = read("style.css")
    assert ".skel" in css
    assert "2400px" not in css


def test_no_pie_donut_or_gauge():
    app = read("app.js")
    assert "ringwrap" not in app and 'class="ring"' not in app and "stroke-dasharray" not in app
    for name in (*JS, "style.css", "lg8.css", "trend.css", "terminal.css"):
        assert "conic-gradient" not in read(name), name
    assert "trackbars" in app  # sorted labelled bars replace the donut


def test_stale_badge_wired_in_next_to_asof():
    html, app = read("index.html"), read("app.js")
    assert 'id="asofbadge"' in html and 'src="answer.js' in html
    assert "ANSWER.badge" in app and "answerHeader" in app


def test_five_states_have_designed_empty_copy():
    assert "will appear" in read("app.js")  # empty state says what shows up and what creates it


def test_no_glow_in_js():
    for name in JS:
        txt = read(name)
        assert "shadowColor" not in txt and not re.search(r"shadowBlur\s*=\s*[1-9]", txt), name
        assert not re.search(r"\bglow\b", txt, re.I), name
        assert "drop-shadow" not in txt, name


def test_cyan_is_selection_only_in_chart_palettes():
    v5 = read("v5.js")
    pals = [re.search(r"var RGC = \{[^}]*\}", v5).group(0), re.search(r"var COL = \{[^}]*\}", v5).group(0),
            re.search(r"var COL = \{[^}]*\}", read("kronos.js")).group(0)]
    for pal in pals:
        assert len(re.findall(r"#34e0d6", pal, re.I)) <= 1, pal
        assert "sel:" in pal or "#34e0d6" not in pal, pal


def test_no_uppercase_chart_labels():
    v5, term = read("v5.js"), read("terminal.js")
    for bad in ('"+12 MO"', '"+20 DAYS"', '"90TH ', '"50TH ', '"10TH '):
        assert bad not in v5 and bad not in term, bad


def test_no_shouting_in_chart_and_regime_labels():
    v5, term = read("v5.js"), read("terminal.js")
    for bad in (">WEEKLY<", ">DAILY<", ">VOLUME<", '"FROM HERE"', '"ROUND "', "s.name.toUpperCase()"):
        assert bad not in v5, bad
    assert "reg.label.slice(1).toLowerCase()" in term and "rg.label.slice(1).toLowerCase()" in v5
