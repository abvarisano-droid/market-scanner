"""The range terminal on the front page: there, moving, honest about it, and still when it should be (headless browser)."""
import datetime as dt
import functools
import http.server
import json
import re
import threading
from pathlib import Path

import pytest

from scripts import prerender

pw = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).resolve().parent.parent / "site"
FRAME = "document.getElementById('tmc').toDataURL()"
SHIFT = """window.__cls = 0; new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; })
  .observe({type: 'layout-shift', buffered: true});"""


@pytest.fixture(scope="module")
def base():
    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/index.html"
    srv.shutdown()


@pytest.fixture(scope="module")
def browser():
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as exc:
            pytest.skip(f"no browser: {exc}")
        yield br
        br.close()


@pytest.fixture
def open_page(browser, base):
    made = []

    def go(width=1280, height=800, before=None, **kw):
        ctx = browser.new_context(viewport={"width": width, "height": height}, **kw)
        made.append(ctx)
        pg = ctx.new_page()
        pg.errors = []
        pg.on("pageerror", lambda e: pg.errors.append(str(e)))
        pg.add_init_script(SHIFT)
        if before:
            before(pg)
        pg.goto(base)
        return pg
    yield go
    for ctx in made:
        ctx.close()


def drawn(pg):
    """Real numbers are in and the chart is on screen."""
    pg.wait_for_function("/\\d/.test((document.getElementById('tmlast') || {}).textContent || '')", timeout=20000)
    pg.locator("#tmc").scroll_into_view_if_needed()
    pg.wait_for_timeout(300)


def moves(pg, wait=400):
    a = pg.evaluate(FRAME)
    pg.wait_for_timeout(wait)
    return a != pg.evaluate(FRAME)


def test_static_page_reserves_the_terminal_right_after_the_first_answer():
    page = (SITE / "index.html").read_text()
    assert 'id="tmhost"' in page, "no terminal in the static front page"
    host = page.index('id="tmhost"')
    assert page.index('id="asofbadge"') < page.index('class="answerline"') < page.index('class="metrics"') < host < page.index('class="pr-setups"')
    summary = json.loads((SITE / "data" / "summary.json").read_text())
    assert prerender.build(summary, {}).count('id="tmhost"') == 1, "the daily scan rewrites this block, so prerender.py must write the host"


@pytest.mark.parametrize("width,height", [(390, 844), (1280, 800)])
def test_moves_on_the_landing_without_shifting_the_page(open_page, width, height):
    pg = open_page(width, height)
    drawn(pg)
    assert moves(pg)
    assert pg.locator("#tmc").count() == 1
    assert pg.evaluate("document.getElementById('tm').getBoundingClientRect().top + scrollY") < 900, "it belongs near the top"
    assert pg.evaluate("window.__cls") == 0
    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    assert pg.errors == []


@pytest.mark.parametrize("width", [320, 600, 768, 899, 900, 1024, 1600])
def test_reserved_height_holds_at_every_width(open_page, width):
    pg = open_page(width, 900)
    drawn(pg)
    assert pg.evaluate("window.__cls") == 0
    grew = pg.evaluate("(() => { const h = document.getElementById('tmhost'); return h.offsetHeight - parseFloat(getComputedStyle(h).minHeight); })()")
    assert grew <= 0, f"content is {grew}px taller than the reserved height"


def test_real_numbers_and_honest_labels_are_visible(open_page):
    pg = open_page()
    drawn(pg)
    v5 = json.loads((SITE / "data" / "v5.json").read_text())["stocks"]
    t = pg.locator("#tmt b").inner_text()
    chart = json.loads((SITE / "data" / "charts" / f"{t}.json").read_text())
    assert v5[t]["name"] in pg.locator("#tmt").inner_text()
    assert float(pg.locator("#tmlast").inner_text()) == pytest.approx(chart["dc"][-1], abs=0.006)
    assert chart["asof"] in pg.locator("#tmt .score-date").inner_text()
    for words in ("Illustrative motion, not market data", "Not investment advice", "simulated range, not a prediction"):
        assert pg.locator("#tm").get_by_text(re.compile(words)).first.is_visible(), words
    desc = pg.locator("#" + pg.locator("#tmc").get_attribute("aria-describedby")).text_content()
    for i in ("tmlast", "tm10", "tm50", "tm90"):
        assert pg.locator("#" + i).inner_text() in desc


@pytest.mark.parametrize("days,word", [(1, "Fresh"), (5, "Stale")])
def test_says_when_the_scan_is_stale(open_page, days, word):
    asof = json.loads((SITE / "data" / "summary.json").read_text())["asof"]
    now = dt.datetime.fromisoformat(asof + "T15:00:00+00:00") + dt.timedelta(days=days)
    pg = open_page(before=lambda p: p.clock.set_system_time(now))
    drawn(pg)
    assert pg.locator("#tmt .score-date").inner_text() == f"{word} {asof}"


def test_reduced_motion_is_one_still_frame(open_page):
    pg = open_page(reduced_motion="reduce")
    drawn(pg)
    assert not moves(pg, 800)
    assert not pg.locator("#tmp").is_visible()
    assert pg.evaluate("(() => { const c = document.getElementById('tmc'), d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; return d.some(v => v > 0); })()")


def test_pause_works_and_is_remembered_while_the_page_is_open(open_page):
    pg = open_page()
    drawn(pg)
    b = pg.locator("#tmp")
    b.click()
    assert b.inner_text() == "Play motion" and not moves(pg)
    pg.evaluate("window.oldCanvas = document.getElementById('tmc'); location.hash = '#/how'")
    pg.wait_for_function("!document.getElementById('tmc')")
    pg.evaluate("location.hash = '#/'")
    pg.wait_for_function("document.getElementById('tmc') && document.getElementById('tmc') !== window.oldCanvas", timeout=20000)
    drawn(pg)
    assert b.inner_text() == "Play motion" and not moves(pg)
    b.click()
    assert b.inner_text() == "Pause motion" and moves(pg)


def test_stops_when_the_tab_is_hidden_or_it_is_off_screen(open_page):
    pg = open_page()
    drawn(pg)
    hide = "v => { Object.defineProperty(document, 'hidden', {configurable: true, value: v}); document.dispatchEvent(new Event('visibilitychange')); }"
    pg.evaluate(hide, True)
    assert not moves(pg)
    pg.evaluate(hide, False)
    assert moves(pg)
    pg.evaluate("window.scrollTo(0, document.body.scrollHeight)")
    pg.wait_for_timeout(300)
    assert not moves(pg)
    pg.locator("#tmc").scroll_into_view_if_needed()
    pg.wait_for_timeout(300)
    assert moves(pg)


def test_a_missing_price_file_says_so_and_keeps_the_page_still(open_page):
    pg = open_page(before=lambda p: p.route("**/data/charts/*", lambda r: r.fulfill(status=404, body="")))
    pg.wait_for_selector("#tmerr:visible", timeout=20000)
    assert "could not be opened" in pg.locator("#tmerr").inner_text()
    assert pg.evaluate("window.__cls") == 0


def test_a_lost_script_leaves_words_not_an_empty_box(open_page):
    pg = open_page(before=lambda p: p.route("**/terminal.js*", lambda r: r.abort()))
    pg.wait_for_selector("#landing-live", timeout=20000)
    assert "could not be opened" in pg.locator("#tmhost").inner_text()
    assert pg.evaluate("window.__cls") == 0
