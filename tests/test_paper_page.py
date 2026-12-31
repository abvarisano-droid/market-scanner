"""The Paper trades page in a headless browser, fed made-up data: the answer first, the live days, short trade rows."""
import functools
import http.server
import json
import threading
from datetime import date, timedelta
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).resolve().parent.parent / "site"


def data(days_done=0, waiting=3):
    def trade(i, open_=False):
        return {"ticker": f"T{i:02d}", "name": "A Rather Long Company Name Holdings Corporation", "market": "NYSE",
                "side": "long", "view": "swing", "entry_day": "2026-11-03", "entry": 1234.5,
                "exit_day": None if open_ else "2026-11-10", "exit": 1250.0,
                "result": (i - 6) / 100, "reason": "still open" if open_ else "gap_stop", "flag": ""}

    days = [(date(2026, 11, 3) + timedelta(days=i)).isoformat() for i in range(40)]
    curve = [[d, 100000 - 131 * i, 100000 - 121 * i] for i, d in enumerate(days)]
    part = {"trades": 25, "longs": 20, "shorts": 5, "wins": 9, "end_equity": 94885.99, "worst_fall": -0.061,
            "spy_from": "2026-11-03", "spy_return": -0.047, "short_refused": 2, "missed": 0, "gaps": [], "curve": curve,
            "open": [], "closed": [trade(i) for i in range(25)],
            "voided": [{"ticker": "VVV", "side": "long", "day": "2026-11-04", "reason": "gross cap: full"}]}
    live = dict(part, trades=0, curve=[], closed=[], voided=[], end_equity=100000.0, spy_from=None, spy_return=None,
                start="2027-01-04", of=20, days_done=days_done, waiting=waiting, ended=False)
    rebuilt = dict(part, made="2026-12-31", no_scan=["2026-11-05", "2026-11-20"])
    rebuilt.update({"from": "2026-11-03", "to": "2026-12-30"})
    return {"as_of": "2026-12-31T10:37:06Z", "live": live, "rebuilt": rebuilt,
            "rules": {"start_equity": 100000.0, "weight": 0.02, "max_new_per_day": 10, "max_hold_sessions": 5,
                      "cost_bps_per_side": 15.0, "min_price": 5.0, "min_dollar_volume": 20000000.0,
                      "first_version_end": 104428.68}}


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 64  # the page asks for a dozen scripts at once; the default 5 drops some


@pytest.fixture(scope="module")
def site():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    h.log_message = lambda *a, **k: None
    srv = Server(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    with pw.sync_playwright() as p:
        try:
            br = p.chromium.launch()
        except Exception as exc:
            srv.shutdown()
            pytest.skip(f"no browser: {exc}")

        def open_(width=390, payload=None, text=1):
            pg = br.new_context(viewport={"width": width, "height": 844}).new_page()
            pg.route("**/data/paper.json", lambda r: r.fulfill(json=payload or data()))
            pg.add_init_script("""window.__cls = 0; new PerformanceObserver(l => { for (const e of l.getEntries())
                if (!e.hadRecentInput) window.__cls += e.value; }).observe({type: 'layout-shift', buffered: true});""")
            pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html#/paper")
            pg.wait_for_selector(".pp-answer", timeout=15000)
            if text != 1:  # text only zoom: every font size doubled
                pg.evaluate("""k => { const all = [...document.querySelectorAll('.paper, .paper *')];
                    const px = all.map(e => parseFloat(getComputedStyle(e).fontSize));
                    all.forEach((e, i) => { e.style.fontSize = px[i] * k + 'px'; e.style.lineHeight = '1.4'; }); }""", text)
            return pg

        yield open_
        br.close()
    srv.shutdown()


def test_the_answer_comes_first_in_words_with_its_dates_and_mark(site):
    pg = site()
    answer = pg.inner_text(".pp-answer")
    assert "minus 5.1 percent" in answer and "S&P 500 minus 4.7 percent" in answer
    hero = pg.inner_text(".pp-top")
    assert "3 Nov to 30 Dec 2026" in hero and "Test on past days" in hero and "Not investment advice." in hero
    assert "rebuilt afterwards" not in pg.inner_text(".paper").lower()
    assert "rebuilt afterwards" not in pg.inner_html(".paper").lower()  # chart labels too
    assert "Data as of 31 Dec 2026" in hero
    for limit in ("play money", "No real orders", "prove nothing", "borrow fees", "dividends", "exchange rates",
                  "own currency", "short time"):
        assert limit.lower() in hero.lower(), limit


def test_headings_stay_true_later_and_waiting_picks_are_plain(site):
    pg = site()
    heads = pg.locator(".paper h2").all_inner_texts()
    assert "Live, 20 trading days from 4 Jan 2027" in heads
    assert "Test on past days, 3 Nov to 30 Dec 2026" in heads
    assert "Trades, test on past days" in heads
    assert "3 picks have no entry price yet." in pg.inner_text(".paper")
    assert "1 pick has no entry price yet." in site(payload=data(waiting=1)).inner_text(".paper")


def test_the_live_part_is_a_row_of_twenty_days_that_fills(site):
    pg = site()
    assert pg.locator(".pp-days li").count() == 20 and pg.locator(".pp-days li.done").count() == 0
    assert site(payload=data(days_done=3)).locator(".pp-days li.done").count() == 3


def test_the_chart_names_both_lines_at_their_ends_and_ticks_days_without_a_scan(site):
    pg = site()
    ends = pg.locator(".pp-chart").first.locator(".pp-end").all_inner_texts()
    assert sorted(" ".join(x.split()) for x in ends) == ["Paper book 94,891", "S&P 500 95,281"]
    assert pg.locator(".pp-tick").count() == 1 or pg.locator(".pp-tick").count() == 2
    label = pg.locator(".pp-plot").first.get_attribute("aria-label")
    assert "Paper book" in label and "94,891" in label and "3 Nov 2026" in label
    assert "Days without a scan: 5 Nov 2026, 20 Nov 2026" in pg.inner_text("#pp-method")


def test_trades_are_short_rows_newest_ten_then_all_and_voided_picks_have_reasons(site):
    pg = site()
    closed = pg.locator(".pp-closed li")
    assert closed.count() == 10 and closed.first.inner_text().startswith("T24")
    assert max(closed.nth(i).bounding_box()["height"] for i in range(10)) <= 80
    pg.get_by_role("button", name="Show all 25").click()
    assert closed.count() == 25
    assert "VVV" in pg.inner_text(".pp-voided") and "gross cap: full" in pg.inner_text(".pp-voided")


@pytest.mark.parametrize("width,text", [(390, 1), (1280, 1), (390, 2), (1280, 2)])
def test_no_sideways_scroll_no_shift_and_targets_of_44px(site, width, text):
    pg = site(width, data(days_done=2), text)
    pg.wait_for_timeout(300)
    wide = pg.evaluate("""w => [...document.querySelectorAll('.paper *')].filter(e => {
        const r = e.getBoundingClientRect(); return r.width && (r.right > w + 1 || r.left < -1); }).map(e => e.className)""", width)
    assert wide == []
    assert pg.evaluate("document.documentElement.scrollWidth") <= width
    small = pg.evaluate("""() => [...document.querySelectorAll('.paper a, .paper button')].filter(e => {
        const r = e.getBoundingClientRect(); return r.width && (r.height < 44 || r.width < 44); }).map(e => e.outerHTML.slice(0, 80))""")
    assert small == []
    if text == 1:
        assert pg.evaluate("window.__cls") < 0.01
