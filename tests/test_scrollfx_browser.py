"""Lenis must not keep easing after in-app navigation or Home: wheel scroll, then click a nav link or press Home mid-lerp,
and the page has to land at the top. Headless Chromium, desktop pointer (Lenis only loads on hover + fine pointer)."""
import functools
import http.server
import os
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).resolve().parent.parent / "site"


def _serve():
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _launch(p):
    exe = os.environ.get("PW_CHROMIUM")
    try:
        return p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
    except Exception as exc:
        pytest.skip(f"no browser: {exc}")


def _open(br, port):
    pg = br.new_page(viewport={"width": 1280, "height": 800})
    pg.goto(f"http://127.0.0.1:{port}/index.html#/")
    pg.wait_for_selector("#app .lhero", timeout=15000)
    pg.wait_for_function("!!window.__lenis", timeout=10000)
    pg.mouse.move(700, 400)
    return pg


def _settle(pg, ms=1600):
    pg.wait_for_timeout(ms)
    return pg.evaluate("window.pageYOffset")


@pytest.mark.parametrize("route", ["#/track", "#/scan"])
def test_nav_mid_lerp_lands_at_top(route):
    srv = _serve()
    try:
        with pw.sync_playwright() as p:
            br = _launch(p)
            pg = _open(br, srv.server_port)
            for _ in range(6):
                pg.mouse.wheel(0, 250)
            pg.wait_for_timeout(150)
            assert pg.evaluate("window.pageYOffset") > 0
            pg.click(f'nav a[href="{route}"]')
            assert pg.evaluate("location.hash") == route
            assert _settle(pg) == 0
            br.close()
    finally:
        srv.shutdown()


def test_home_key_mid_lerp_lands_at_top():
    srv = _serve()
    try:
        with pw.sync_playwright() as p:
            br = _launch(p)
            pg = _open(br, srv.server_port)
            for _ in range(6):
                pg.mouse.wheel(0, 250)
            pg.wait_for_timeout(150)
            pg.evaluate("document.activeElement && document.activeElement.blur && document.activeElement.blur()")
            pg.keyboard.press("Home")
            assert _settle(pg) == 0
            br.close()
    finally:
        srv.shutdown()
