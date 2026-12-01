"""Every page that has the main nav must list the same links, in the same order."""
import re
from pathlib import Path

SITE = Path(__file__).resolve().parent.parent / "site"

NAV_BLOCK = re.compile(r'<nav aria-label="Main">(.*?)</nav>', re.S)
LINK = re.compile(r'<a\b[^>]*?\bdata-nav="([^"]+)"[^>]*>(.*?)</a>', re.S)
SPAN = re.compile(r"<span>([^<]*)</span>")


def nav_pairs(html):
    block = NAV_BLOCK.search(html)
    assert block, "nav block not found"
    pairs = []
    for nav_value, inner in LINK.findall(block.group(1)):
        span = SPAN.search(inner)
        assert span, f"nav link {nav_value!r} has no <span> label"
        pairs.append((nav_value, span.group(1)))
    return pairs


def pages_with_nav():
    return sorted(p for p in SITE.glob("*.html") if '<nav aria-label="Main">' in p.read_text(encoding="utf-8"))


def test_index_nav_has_eight_entries():
    pairs = nav_pairs((SITE / "index.html").read_text(encoding="utf-8"))
    assert len(pairs) == 8, pairs


def test_every_page_nav_matches_index():
    expected = nav_pairs((SITE / "index.html").read_text(encoding="utf-8"))
    pages = pages_with_nav()
    assert SITE / "arb.html" in pages
    for page in pages:
        got = nav_pairs(page.read_text(encoding="utf-8"))
        assert got == expected, f"{page.name} nav differs from index.html: {got}"
