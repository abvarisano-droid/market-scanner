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


@pytest.mark.parametrize("width", [320, 360, 375, 390, 600, 768, 899, 900, 1024, 1600])
def test_reserved_height_holds_at_every_width(open_page, width):
    pg = open_page(width, 900)
    drawn(pg)
    assert pg.evaluate("window.__cls") == 0
    grew = pg.evaluate("(() => { const h = document.getElementById('tmhost'); return h.offsetHeight - parseFloat(getComputedStyle(h).minHeight); })()")
    assert grew <= 0, f"content is {grew}px taller than the reserved height"


def names_by_length():
    stocks = json.loads((SITE / "data" / "v5.json").read_text())["stocks"]
    names = sorted((s["name"] for s in stocks.values() if s.get("name")), key=lambda n: (len(n), n))
    return {"shortest": names[0], "longest": names[-1]}


@pytest.mark.parametrize("which", ["shortest", "longest"])
@pytest.mark.parametrize("width", [320, 360, 375, 390, 600, 768, 899, 900, 1024, 1600])
def test_reserved_height_holds_for_any_company_name(open_page, width, which):
    """The featured stock changes with the night's data, so every name in it has to fit the reserved height."""
    name = names_by_length()[which]

    def rename(route):
        body = route.fetch().json()
        for stock in body["stocks"].values():
            stock["name"] = name
        route.fulfill(json=body)
    pg = open_page(width, 900, before=lambda p: p.route("**/data/v5.json*", rename))
    drawn(pg)
    assert pg.locator("#tmt > span").first.text_content() == name, "the full name, not a cut one"
    assert pg.locator("#tmt > span").first.evaluate("e => e.scrollWidth <= e.clientWidth + 1 || getComputedStyle(e).overflow == 'visible'")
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
    assert "Prices to " + chart["asof"] in pg.locator("#tmt .panel-dates").inner_text()
    for words in ("Illustrative motion, not market data", "Not investment advice", "simulated range, not a prediction"):
        assert pg.locator("#tm").get_by_text(re.compile(words)).first.is_visible(), words
    desc = pg.locator("#" + pg.locator("#tmc").get_attribute("aria-describedby")).text_content()
    for i in ("tmlast", "tm10", "tm50", "tm90"):
        assert pg.locator("#" + i).inner_text() in desc


@pytest.mark.parametrize("days,word", [(1, "Fresh"), (5, "Stale")])
def test_says_when_the_scan_is_stale(open_page, days, word):
    asof = json.loads((SITE / "data" / "summary.json").read_text())["asof"]
    now = dt.datetime.fromisoformat(asof + "T15:00:00+00:00") + dt.timedelta(days=days)
    def before(p):
        p.clock.set_system_time(now)
        p.route("**/data/watchdog.json", lambda r: r.fulfill(json={"missed": []}))
    pg = open_page(before=before)
    drawn(pg)
    assert pg.locator("#tmt .score-date").inner_text() == asof
    assert word in pg.locator("#asofbadge").inner_text()
    t = pg.locator("#tmt b").inner_text()
    prices = json.loads((SITE / "data" / "charts" / f"{t}.json").read_text())["asof"]
    says = pg.locator("#tmt .panel-dates").inner_text()
    assert says.startswith(f"Scan: {asof}") and f"Prices to {prices}" in says


def test_a_kept_older_chart_says_its_own_date(open_page):
    """A chart kept from an earlier night: the scan stays fresh and the panel says how old the price is."""
    asof = dt.date.fromisoformat(json.loads((SITE / "data" / "summary.json").read_text())["asof"])
    old = str(asof - dt.timedelta(days=12))

    def older(route):
        body = route.fetch().json()
        route.fulfill(json={**body, "asof": old})

    def before(p):
        p.clock.set_system_time(dt.datetime.fromisoformat(f"{asof}T15:00:00+00:00") + dt.timedelta(days=1))
        p.route("**/data/charts/*.json", older)
    pg = open_page(before=before)
    drawn(pg)
    assert pg.locator("#tmt .panel-dates").inner_text().split("\n") == [f"Scan: {asof}", f"Prices to {old}, stale"]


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


def test_missed_scan_has_no_fresh_verdict_anywhere(open_page):
    day = dt.date.fromisoformat(json.loads((SITE / "data" / "summary.json").read_text())["asof"])
    missed = day - dt.timedelta(days=1)
    while missed.weekday() >= 5:
        missed -= dt.timedelta(days=1)

    def before(p):
        p.clock.set_system_time(dt.datetime.fromisoformat(f"{day}T15:00:00+00:00"))
        p.route("**/data/watchdog.json", lambda r: r.fulfill(json={"missed": [str(missed)]}))

    pg = open_page(before=before)
    drawn(pg)
    pg.wait_for_selector("#wd:visible")
    assert str(missed) in pg.inner_text("#asofbadge")
    assert str(day) in pg.inner_text("#tmlog")
    assert "Fresh" not in pg.inner_text("body")


TOP = "document.getElementById('app').getBoundingClientRect().top + scrollY"


@pytest.mark.parametrize("case,words", [("loaded", "Fresh"), ("missed", "Earlier scan missed on"),
                                        ("late", "Scan missed, 1 day old"), ("failed", "could not be read")])
def test_the_badge_keeps_its_height_from_built_page_to_verdict(open_page, base, case, words):
    """The built badge, the pending one and every verdict take the same room, so the page under it never jumps."""
    day = dt.date.fromisoformat(json.loads((SITE / "data" / "summary.json").read_text())["asof"])
    missed = day + dt.timedelta(days=-1 if case == "missed" else 1)
    for width in (320, 360, 375, 390, 479, 480, 599, 600, 768, 899, 900, 1024, 1280, 1600):
        built = open_page(width, 900, java_script_enabled=False).evaluate(TOP)
        held = []

        def before(p):
            p.clock.set_system_time(dt.datetime.fromisoformat(f"{day}T15:00:00+00:00") + dt.timedelta(days=case == "late"))
            p.route("**/data/watchdog.json", held.append)
        pg = open_page(width, 900, before=before)
        pg.wait_for_selector("#asofbadge:has-text('Checking for missed scans')", timeout=20000)
        pg.wait_for_selector("#app .metrics", timeout=20000)
        assert pg.evaluate(TOP) == built, f"{width}px: pending"
        assert "Fresh" not in pg.inner_text("#asofbadge")
        if case == "failed":
            held[0].fulfill(status=404, body="")
        else:
            held[0].fulfill(json={"missed": [] if case == "loaded" else [str(missed)]})
        pg.wait_for_selector(f"#asofbadge:has-text('{words}')")
        assert pg.evaluate(TOP) == built, f"{width}px: {case}"
        for context in pg.context.browser.contexts:
            context.close()


@pytest.mark.parametrize("width", [320, 390, 600, 900, 1280])
def test_the_arb_badge_holds_its_room_before_the_deals_load(open_page, base, width):
    held = []
    pg = open_page(width, 900, before=lambda p: p.route("**/data/arb.json", held.append))
    pg.goto(base.replace("index.html", "arb.html"))
    height = "document.getElementById('asofbadge').offsetHeight"
    empty = pg.evaluate(height)
    held[-1].fulfill(path=str(SITE / "data" / "arb.json"))
    pg.wait_for_selector("#asofbadge:has-text('Prices:')")
    assert pg.evaluate(height) == empty
