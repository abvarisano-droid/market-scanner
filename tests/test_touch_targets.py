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
    assert first.locator(".score-date").inner_text() == page.locator("#asofbadge").get_attribute("data-asof")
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


def test_marks_on_calls_published_after_entry(page):
    """Fixed marks laid over the committed file, so a night with other calls cannot change what is tested here."""
    late = {"published": "2026-12-24T11:17Z", "published_from": "main_commit", "entry_close": "2026-12-24T06:30Z"}
    rate = lambda v: {"5": {"hit_rate_pct": v, "graded": 9, "graded_calls": 9}}

    def marked(route):
        t = route.fetch().json()
        row = {"label": "Bullish", "window": 5, "stock_return": 0.01, "excess": 0.01, "lens": "swing", "date": "2999-01-01"}
        t["graded"] = [{**row, "ticker": "7203.T", "late": late}, {**row, "ticker": "LOST", "time_unknown": True},
                       {**row, "ticker": "MU", "prices_of": "2026-12-21"}]
        t["published_late"] = {"marked": 1, "time_unknown": 1, "no_entry_yet": 0, "all_views": {"with": rate(51.9), "without": rate(51.8)},
                               "graded_marked": {k: {"5": 1, "20": 1, "60": 0} for k in ("all", "mispricing", "short_term", "swing")},
                               "without": {"calls": 2, "by_lens": {}},
                               "old_prices": [{"date": "2026-12-22", "prices_of": "2026-12-21", "calls": 1, "tickers": ["MU"]}],
                               "calls": [{"ticker": "7203.T", "date": "2026-12-23", "lens": "swing", "late": late}]}
        route.fulfill(json=t)
    page.route("**/data/track.json", marked)
    try:
        page.goto(page.base + "index.html#/track")
        page.reload()
        page.wait_for_selector("#late-calls")
        says = page.inner_text("#late-calls .note")  # in view without a tap
        assert "Includes 1 of " in says and "is 51.8% instead of 51.9%" in says and "For 1 call the time is unknown" in says
        assert "The 1 call of Dec 22 was built on the S&P 500 and US closing prices of Dec 21" in says
        names = page.locator("table .mark summary")
        assert names.all_inner_texts() == ["Published after entry", "Time unknown", "Built on Dec 21 prices"]
        assert names.first.bounding_box()["height"] >= 44
        assert not page.get_by_text("Published Dec 24, 11:17 UTC").last.is_visible()
        names.first.tap()
        shown = page.locator("table .mark p").first
        assert shown.is_visible() and shown.inner_text() == "Published Dec 24, 11:17 UTC. Its entry price is the close of Dec 24, 06:30 UTC."
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    finally:
        page.unroute("**/data/track.json")
