"""One movement: a pressed ticker becomes the stock page's head. Only where View Transitions exist, never with
reduced motion; the stock page's heading takes focus."""
import functools
import http.server
import threading
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1] / "site"


def test_the_movement_is_guarded_and_the_heading_takes_focus():
    js = (SITE / "a11y.js").read_text()
    assert "!document.startViewTransition" in js and '"(prefers-reduced-motion: reduce)").matches) return draw()' in js
    assert 'app.querySelector("h1"), el = head || app' in js
    assert "MOVE(route, e); else route()" in (SITE / "app.js").read_text()
    assert 'class=\\"tkhead\\"' in (SITE / "v5.js").read_text()


@pytest.mark.parametrize("motion", ["no-preference", "reduce"])
def test_press_and_back_in_a_browser(motion):
    """Press a ticker: the stock page's heading has focus. Back: the same row has focus, at the same scroll place.
    With reduced motion no View Transition starts."""
    pw = pytest.importorskip("playwright.sync_api")
    serve = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    serve.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), serve)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            pg = br.new_page(viewport={"width": 390, "height": 700}, reduced_motion=motion)
            pg.add_init_script("""window.moves = 0; var vt = document.startViewTransition;
                if (vt) document.startViewTransition = function (f) { window.moves++; return vt.call(document, f); };""")
            pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html#/")
            links = pg.locator('#app a[href^="#/stock/"]:not(#lcs):visible')  # the ticker rows, not the lookup button
            links.first.wait_for(timeout=15000)
            pg.wait_for_timeout(1000)
            row = links.last
            href = row.get_attribute("href")
            row.evaluate("a => window.scrollBy(0, a.getBoundingClientRect().top - 300)")
            top = row.evaluate("a => a.getBoundingClientRect().top")
            assert pg.evaluate("window.scrollY") > 0
            row.click()
            pg.wait_for_function("document.activeElement.tagName === 'H1' && !!document.activeElement.querySelector('.tkhead')")
            pg.wait_for_timeout(600)
            pg.go_back()
            pg.wait_for_function("h => document.activeElement.getAttribute('href') === h", arg=href)
            pg.wait_for_timeout(600)
            assert abs(pg.evaluate("document.activeElement.getBoundingClientRect().top") - top) <= 2
            assert pg.evaluate("window.moves") == (0 if motion == "reduce" else 2)
            br.close()
    finally:
        srv.shutdown()
