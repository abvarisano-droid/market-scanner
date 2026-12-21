"""Real touch taps just outside the visible box land on .info, a.fig and the arb U flag: their 44px ::after hit areas work. Headless browser at 390 px."""
import functools
import http.server
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).resolve().parent.parent / "site"

RECORD = """() => { window.__hit = null;
  document.addEventListener("click", e => { window.__hit = e.target; e.preventDefault(); }, true); }"""


@pytest.fixture(scope="module")
def page():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as exc:
            srv.shutdown()
            pytest.skip(f"no browser: {exc}")
        ctx = br.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True)
        pg = ctx.new_page()
        pg.base = f"http://127.0.0.1:{srv.server_port}/"
        yield pg
        br.close()
    srv.shutdown()


def tap_outside(pg, selector, dx, dy):
    """Tap at (center + dx, center + dy): outside the visible box, inside the 44px hit area. True if the element got the click."""
    el = pg.locator(selector).first
    el.scroll_into_view_if_needed()
    b = el.bounding_box()
    x, y = b["x"] + b["width"] / 2 + dx, b["y"] + b["height"] / 2 + dy
    assert not (b["x"] <= x <= b["x"] + b["width"] and b["y"] <= y <= b["y"] + b["height"]), "point must be outside the visible box"
    # hit test first: Chromium's touch adjustment can snap a near miss onto a nearby control, so the tap alone proves nothing
    if not pg.evaluate("([sel, x, y]) => { const t = document.elementFromPoint(x, y); return !!t && !!t.closest(sel); }", [selector, x, y]):
        return False
    pg.evaluate(RECORD)
    pg.touchscreen.tap(x, y)
    pg.wait_for_timeout(100)
    return pg.evaluate("(sel) => { const t = window.__hit; return !!t && !!t.closest(sel); }", selector)


def test_info_button_hit_area(page):
    page.goto(page.base + "index.html#/stock/BETR")
    page.wait_for_selector("button.info", timeout=15000)
    b = page.locator("button.info").first.bounding_box()
    assert tap_outside(page, "button.info", b["width"] / 2 + 8, 0)  # 8px beyond the right edge
    assert tap_outside(page, "button.info", 0, -(b["height"] / 2 + 8))  # 8px above the top edge


def test_filing_figure_link_hit_area(page):
    page.goto(page.base + "index.html#/longterm")
    page.wait_for_selector("a.fig", timeout=15000)
    b = page.locator("a.fig").first.bounding_box()
    assert b["height"] < 36, "figure link is a small target"
    assert tap_outside(page, "a.fig", 0, b["height"] / 2 + 8)  # below the text, inside the 44px area


def test_arb_unverified_flag_hit_area(page):
    page.goto(page.base + "arb.html")
    page.wait_for_selector("a.arb-u", timeout=15000)
    b = page.locator("a.arb-u").first.bounding_box()
    assert tap_outside(page, "a.arb-u", b["width"] / 2 + 8, 0)
    assert tap_outside(page, "a.arb-u", 0, b["height"] / 2 + 8)


def test_today_mobile_scores_and_focus(page):
    page.goto(page.base)
    page.wait_for_selector(".pr-setups .tk a")
    assert "Daily scan" in page.locator("#asofbadge").inner_text()
    score = page.locator(".pr-setups td.num").first.bounding_box()
    assert score["x"] + score["width"] <= page.viewport_size["width"]
    first = page.locator(".pr-setups .tk a").first
    first.focus()
    for _ in range(12):
        page.keyboard.press("Tab")
        assert page.evaluate("""() => document.activeElement.getBoundingClientRect().bottom
            <= document.querySelector('.top nav').getBoundingClientRect().top""")


def test_market_table_keyboard_scroll(page):
    page.goto(page.base + "index.html#/market")
    region = page.get_by_role("region", name="Breadth by group")
    region.wait_for(timeout=5000)
    region.focus()
    assert region.evaluate("el => document.activeElement === el")
    assert region.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    assert page.locator(".mk-table.cardtbl tbody tr").count() >= 1
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def test_track_and_score_dates(page):
    page.goto(page.base + "index.html#/track")
    page.wait_for_selector("#weekly tbody tr")
    assert "Not investment advice" in page.inner_text("#app")
    assert "Hit rate" in page.inner_text("#weekly")
    page.goto(page.base + "index.html#/")
    page.reload()
    page.wait_for_selector(".pr-setups .score-date")
    first = page.locator(".pr-setups tr").nth(1)
    assert first.locator(".score-date").inner_text().split()[0] in ("Fresh", "Stale")
    assert first.locator("td").last.bounding_box()["x"] + first.locator("td").last.bounding_box()["width"] <= 390


def test_track_rejects_unavailable_weekly_history(page):
    page.route("**/data/v5.json", lambda route: route.fulfill(status=404, body="missing"))
    try:
        page.goto(page.base + "index.html#/track")
        page.reload()
        page.wait_for_selector("#weekly:has-text('unavailable')")
        assert page.locator("#weekly table").count() == 0
    finally:
        page.unroute("**/data/v5.json")


def test_lookup_with_mismatched_date_shows_no_scores(page):
    page.route("**/data/latest.json", lambda r: r.fulfill(json={"asof": "1999-01-01", "lookup": {}}))
    try:
        page.goto(page.base + "index.html#/lookup")
        page.reload()
        page.wait_for_selector("#app h1:has-text('unavailable')")
        assert page.locator("#app .score-date").count() == 0
    finally:
        page.unroute("**/data/latest.json")
