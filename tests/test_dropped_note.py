"""The site shows the dropped-basket note only when the flag is set. Headless browser at 390 and 1280 px."""
import functools
import http.server
import json
import shutil
import threading
from pathlib import Path

import pytest

pw = pytest.importorskip("playwright.sync_api")
SITE = Path(__file__).resolve().parent.parent / "site"


def _serve(root):
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(root))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _site(tmp_path, flag):
    root = tmp_path / ("flag" if flag else "plain")
    shutil.copytree(SITE, root)
    p = root / "data" / "summary.json"
    d = json.loads(p.read_text())
    d["dropped_baskets"] = [{"name": "Russell 2000", "date": d["asof"]}] if flag else []
    p.write_text(json.dumps(d))
    return root, d["asof"]


@pytest.mark.parametrize("flag", [False, True])
def test_note_only_when_dropped(tmp_path, flag):
    root, asof = _site(tmp_path, flag)
    universe = json.loads((root / "data" / "summary.json").read_text())["funnel"]["mispricing"]["universe"]
    srv = _serve(root)
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            for w in (390, 1280):
                pg = br.new_page(viewport={"width": w, "height": 900})
                errs = []
                pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
                pg.on("pageerror", lambda e: errs.append(str(e)))
                for hash_ in ("#/", "#/how"):
                    pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html{hash_}")
                    pg.wait_for_selector("#app:not(.boot) h1, #app h1", timeout=15000)
                    pg.wait_for_timeout(500)
                    n = pg.locator(".dropnote").count()
                    assert n == (1 if flag else 0), (w, hash_)
                    if flag:
                        assert pg.locator(".dropnote").inner_text() == f"Russell 2000 had no usable stocks on {asof}, this scan ran without it ({universe:,} stocks in the scan)."
                    assert pg.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1"), (w, hash_)
                assert errs == [], errs
            br.close()
    finally:
        srv.shutdown()


def test_fallback_note_only_when_flagged(tmp_path):
    """A universe list from a backup source shows a short note on Home and How it works (2026-12-07)."""
    root = tmp_path / "fb"
    shutil.copytree(SITE, root)
    p = root / "data" / "summary.json"
    d = json.loads(p.read_text())
    d["dropped_baskets"] = []
    d["universe_fallbacks"] = [{"name": "Nasdaq 100", "source": "builtin", "count": 30, "asof": None, "stale": False, "date": d["asof"]}]
    p.write_text(json.dumps(d))
    srv = _serve(root)
    try:
        with pw.sync_playwright() as p_:
            try:
                br = p_.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            pg = br.new_page(viewport={"width": 390, "height": 900})
            for hash_ in ("#/", "#/how"):
                pg.goto(f"http://127.0.0.1:{srv.server_port}/index.html{hash_}")
                pg.wait_for_selector("#app:not(.boot) h1, #app h1", timeout=15000)
                pg.wait_for_timeout(500)
                assert pg.locator(".fbnote").count() == 1, hash_
                assert "not the full index (30 stocks)" in pg.locator(".fbnote").inner_text()
            br.close()
    finally:
        srv.shutdown()


@pytest.mark.parametrize("matching", [False, True])
def test_today_snapshot_matches_daily_scan(tmp_path, matching):
    """A newer summary must never relabel older stock scores as current."""
    root = tmp_path / "snapshot"
    shutil.copytree(SITE, root)
    summary = json.loads((root / "data/summary.json").read_text())
    summary["universe_fallbacks"] = []
    (root / "data/summary.json").write_text(json.dumps(summary))
    if not matching:
        index = root / "index.html"
        index.write_text(index.read_text().replace(summary["asof"], "2000-01-01"))
    srv = _serve(root)
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            pg = br.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_port}/")
            pg.wait_for_selector("#lf")
            assert pg.locator("#asofbadge").get_attribute("data-asof") == summary["asof"]
            assert pg.locator("[data-prerender]").count() == int(matching)
            assert pg.locator(".fbnote").count() == 0
            assert pg.locator("#app h1").inner_text() == "Today"
            assert pg.locator(".answerline").is_visible()
            for _ in range(2):
                pg.click("details.more summary")
                pg.click('[data-nav="market"]')
                pg.wait_for_selector(".mk-tw")
                pg.click('[data-nav="home"]')
                pg.wait_for_selector("#lf")
                assert pg.locator("[data-prerender]").count() == int(matching)
                assert pg.locator(".pr-setups").count() == (3 if matching else 0)
                assert pg.locator("#lf").count() == 1
                assert pg.locator(".fbnote").count() == 0
            br.close()
    finally:
        srv.shutdown()


def test_the_first_paint_already_says_it_and_is_kept(tmp_path):
    """The built page holds the dropped-stocks sentence, so the script does not repaint the notes and shift the page."""
    from scripts import prerender
    root, asof = _site(tmp_path, True)
    summary = json.loads((root / "data" / "summary.json").read_text())
    summary["incomplete"] = {"note": "The scan is incomplete."}
    summary["universe_fallbacks"] = [{"name": "Nasdaq 100", "source": "cache", "count": 100, "asof": "2026-10-01",
                                      "stale": True, "date": asof}]
    (root / "data" / "summary.json").write_text(json.dumps(summary))
    universe = summary["funnel"]["mispricing"]["universe"]
    sentence = f"Russell 2000 had no usable stocks on {asof}, this scan ran without it ({universe:,} stocks in the scan)."
    built = prerender.build(summary, {})
    assert built.count(f'<p class="note dropnote" role="status">{sentence}</p>') == 1
    assert built.index("incnote") < built.index("dropnote") < built.index("fbnote")
    assert prerender.run(site_dir=root)
    index = root / "index.html"
    index.write_text(index.read_text().replace('class="note dropnote"', 'data-first class="note dropnote"'))
    srv = _serve(root)
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            pg = br.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_port}/")
            pg.wait_for_selector("#lf")
            assert pg.locator(".dropnote").count() == 1
            assert pg.locator(".dropnote[data-first]").count() == 1  # the first paint itself, not a repaint
            br.close()
    finally:
        srv.shutdown()


def test_a_built_note_for_another_basket_is_repainted(tmp_path):
    """The same number of notes is not the same notes: a page built for another basket shows the data's sentence."""
    from scripts import prerender
    root, asof = _site(tmp_path, True)
    summary = json.loads((root / "data" / "summary.json").read_text())
    index = root / "index.html"
    index.write_text(prerender.fill(index.read_text(), {**summary, "dropped_baskets": [{"name": "KOSPI (Korea)", "date": asof}]}, {}))
    srv = _serve(root)
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            pg = br.new_page(viewport={"width": 390, "height": 844})
            pg.goto(f"http://127.0.0.1:{srv.server_port}/")
            pg.wait_for_selector("#lf")
            assert pg.locator(".dropnote").all_inner_texts()[0].startswith("Russell 2000 had no usable stocks")
            assert pg.locator(".dropnote").count() == 1
            br.close()
    finally:
        srv.shutdown()
