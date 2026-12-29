"""Score provenance: as-of and universe caption, dropped-stock line (answer.js through Node), and the browser captions on Today and Scan."""
import functools
import http.server
import json
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parent.parent / "site"

LATEST = {
    "asof": "2026-12-18",
    "dropped": {"bad values": 0, "illiquid": 96, "no data": 30, "short history": 58, "stale": 0},
    "funnel": {"by_index": {f"I{i}": 1 for i in range(16)}, "mispricing": {"universe": 2577, "passed_checks": 2393}},
}


def run(expr):
    js = f"const A=require({json.dumps(str(SITE / 'answer.js'))});console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_dropped_line_is_computed_from_the_summary():
    assert run(f"A.dropped({json.dumps(LATEST)}, 'mispricing')") == "184 of 2,577 excluded: 96 illiquid, 58 short history, 30 no data"
    none = {**LATEST, "dropped": {"illiquid": 0}}
    assert run(f"A.dropped({json.dumps(none)}, 'mispricing')") == ""


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_provenance_names_the_date_and_universe():
    assert run(f"A.provenance({json.dumps(LATEST)}, 'mispricing')") == "As of 2026-12-18 \u00b7 2,577 stocks across 16 indexes"


def test_browser_captions_and_today_heading():
    pw = pytest.importorskip("playwright.sync_api")
    asof = json.loads((SITE / "data" / "summary.json").read_text())["asof"]
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(SITE))
    h.log_message = lambda *a, **k: None
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        with pw.sync_playwright() as p:
            try:
                br = p.chromium.launch()
            except Exception as exc:
                pytest.skip(f"no browser: {exc}")
            pg = br.new_page(viewport={"width": 1280, "height": 900})
            base = f"http://127.0.0.1:{srv.server_port}/index.html"
            for hash_ in ("#/", "#/scan"):
                pg.goto(base + hash_)
                pg.wait_for_selector("#app:not(.boot) .prov", timeout=15000)
                assert pg.locator(".prov").count() == 1
                text = pg.locator(".prov").inner_text()
                assert f"As of {asof}" in text and "stocks across 16 indexes" in text
                assert pg.locator(".prov a[href='#/how']").count() == 1
                assert "excluded:" in pg.locator(".dropped-line").inner_text()
            pg.goto(base + "#/")
            pg.wait_for_selector("#app:not(.boot) .prov", timeout=15000)
            assert pg.locator("#app h1").first.inner_text() == "Today"
            br.close()
    finally:
        srv.shutdown()
