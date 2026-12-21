"""Phase 2 UI: summary chiclets and 390px table-to-card layouts on non-Today views."""
import functools
import http.server
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).resolve().parent.parent / "site"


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


def no_page_overflow(pg):
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")


def cards_fit(pg, selector):
    table = pg.locator(selector).first
    table.wait_for(timeout=15000)
    assert table.evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    labels = table.locator("tbody [data-label]")
    assert labels.count() >= 1
    box = table.locator("tbody tr").first.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= 391


def test_scan_chiclets_keep_comparison_lines(page):
    page.goto(page.base + "index.html#/scan")
    page.wait_for_selector(".answer .metrics .mc")
    tiles = page.locator(".answer .metrics > div")
    assert tiles.count() >= 5
    heights = [tiles.nth(i).bounding_box()["height"] for i in range(2)]
    assert abs(heights[0] - heights[1]) <= 1
    assert "no prior scan count" in page.locator(".answer .metrics").inner_text()
    gap = page.locator(".answer .metrics").evaluate("el => getComputedStyle(el).gap")
    assert gap.startswith("8px")
    no_page_overflow(page)


def test_today_count_cards_are_unchanged(page):
    page.goto(page.base)
    page.wait_for_selector(".pr .metrics > div")
    assert page.locator(".pr .metrics > div").count() == 4
    assert page.locator(".pr .metrics").evaluate("el => getComputedStyle(el).gap") == "8px"


def test_market_and_track_chiclets(page):
    page.goto(page.base + "index.html#/market")
    page.wait_for_selector(".mk-tile")
    assert page.locator(".mk-tile").count() == 4
    assert page.locator(".mk-tiles").evaluate("el => getComputedStyle(el).gap") == "8px"
    no_page_overflow(page)
    page.goto(page.base + "index.html#/track")
    page.wait_for_selector(".stats .stat")
    assert page.locator(".stats .stat").count() >= 4
    no_page_overflow(page)


def test_non_today_tables_become_cards(page):
    page.goto(page.base + "index.html#/scan")
    page.wait_for_selector(".byix")
    page.click(".byix summary")
    cards_fit(page, ".byix table.cardtbl")
    no_page_overflow(page)

    page.goto(page.base + "index.html#/track")
    page.wait_for_selector("#tw-graded table.cardtbl")
    cards_fit(page, "#tw-graded table.cardtbl")
    page.wait_for_selector("#v5-report table.cardtbl")
    cards_fit(page, "#v5-report table.cardtbl")
    swipe = page.locator("#sw-graded")
    if swipe.count():
        assert swipe.is_hidden()
    no_page_overflow(page)

    page.goto(page.base + "index.html#/market")
    page.wait_for_selector(".mk-table.cardtbl")
    cards_fit(page, ".mk-table.cardtbl")
    no_page_overflow(page)

    page.goto(page.base + "index.html#/longterm")
    page.wait_for_selector("#lttable.cardtbl tbody tr")
    cards_fit(page, "#lttable.cardtbl")
    no_page_overflow(page)

    page.goto(page.base + "index.html#/stock/BETR")
    page.wait_for_selector("#app h1")
    graded = page.locator("table.cardtbl").filter(has=page.locator("th", has_text="Called"))
    if graded.count():
        cards_fit(page, "section:has(h2:text('Graded calls')) table.cardtbl")
    no_page_overflow(page)

    page.goto(page.base + "arb.html")
    page.wait_for_selector("#arb-table.cardtbl tbody tr")
    cards_fit(page, "#arb-table.cardtbl")
    sort = page.locator("#arb-table thead button").first
    assert sort.is_visible()
    box = sort.bounding_box()
    assert box["height"] >= 44
    no_page_overflow(page)


def test_mobile_disclaimer_strip_is_44px(page):
    page.goto(page.base)
    page.wait_for_selector(".v8foot")
    foot = page.locator(".v8foot").bounding_box()
    assert foot["height"] >= 44
    method = page.locator(".v8foot a")
    assert method.bounding_box()["height"] >= 44
    assert "Not investment advice" in page.locator(".v8foot").inner_text()
