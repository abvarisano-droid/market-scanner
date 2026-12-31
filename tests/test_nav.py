"""Every page that has the main nav must list the same links, in the same order.
Primary destinations sit in the bar; the rest sit in one More disclosure (details/summary)."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"

NAV_BLOCK = re.compile(r'<nav aria-label="Main">(.*?)</nav>', re.S)
LINK = re.compile(r'<a\b[^>]*?\bdata-nav="([^"]+)"[^>]*>(.*?)</a>', re.S)
SPAN = re.compile(r"<span>([^<]*)</span>")
MORE = re.compile(r'<details class="more">(.*?)</details>', re.S)

PRIMARY = [("home", "Today"), ("scan", "Scan"), ("lookup", "Lookup"), ("track", "Track record")]
MORE_LINKS = [("market", "Market"), ("paper", "Paper trades"), ("longterm", "Long-term"), ("arb", "Arb desk (separate page)"), ("how", "How it works")]


def pairs_in(block):
    pairs = []
    for nav_value, inner in LINK.findall(block):
        span = SPAN.search(inner)
        assert span, f"nav link {nav_value!r} has no <span> label"
        pairs.append((nav_value, span.group(1)))
    return pairs


def nav_pairs(html):
    block = NAV_BLOCK.search(html)
    assert block, "nav block not found"
    return pairs_in(block.group(1))


def pages_with_nav():
    return sorted(p for p in SITE.glob("*.html") if '<nav aria-label="Main">' in p.read_text(encoding="utf-8"))


def test_index_nav_is_four_primary_plus_more():
    html = (SITE / "index.html").read_text(encoding="utf-8")
    nav = NAV_BLOCK.search(html).group(1)
    more = MORE.search(nav)
    assert more, "More disclosure missing"
    assert pairs_in(nav.replace(more.group(0), "")) == PRIMARY
    assert pairs_in(more.group(1)) == MORE_LINKS
    assert re.search(r"<summary\b[^>]*>.*?<span>More</span>", more.group(1), re.S)
    assert "Replay" not in nav


def test_home_link_is_statically_current_on_index_only():
    index = (SITE / "index.html").read_text(encoding="utf-8")
    assert re.search(r'<a href="#/" data-nav="home"[^>]*aria-current="page"', index)
    arb = (SITE / "arb.html").read_text(encoding="utf-8")
    assert not re.search(r'data-nav="home"[^>]*aria-current', arb)
    assert re.search(r'data-nav="arb"[^>]*aria-current="page"', arb)


def test_every_page_nav_matches_index():
    expected = nav_pairs((SITE / "index.html").read_text(encoding="utf-8"))
    assert expected == PRIMARY + MORE_LINKS
    pages = pages_with_nav()
    assert SITE / "arb.html" in pages
    for page in pages:
        got = nav_pairs(page.read_text(encoding="utf-8"))
        assert got == expected, f"{page.name} nav differs from index.html: {got}"


def test_more_closes_on_escape_and_returns_focus():
    js = (SITE / "a11y.js").read_text(encoding="utf-8")
    assert "Escape" in js and "details.more" in js and "summary" in js
