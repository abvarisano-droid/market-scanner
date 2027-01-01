"""The AI price range (Kronos) was taken off on December 31, 2026: no page shows a range, a forecast line or an
expected price from it; where it stood, one sentence says why, with figures counted from the stored record."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from scripts import export_site as ex
from tests.test_visitor_faults import chart, page, sessions, write_pages

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
node = pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
WHY = "The AI price range was taken off on December 31, 2026, because it did not work"


def kx(expr):
    js = f"const K=require({json.dumps(str(SITE / 'kronos.js'))});console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def rec_of(rows):
    """rows of (middle path, real return, inside)."""
    return {"aim_pct": 80, "window": 20, "pages": {f"T{i}": {"mid": m, "real": r, "inside": n} for i, (m, r, n) in enumerate(rows)}}


@node
def test_the_sentence_counts_inside_and_direction_from_the_record():
    rec = rec_of([(0.05, 0.02, True), (0.05, -0.01, False), (-0.03, -0.02, False), (-0.03, 0.04, False),
                  (0.01, None, None)])  # no real close: not counted
    assert kx(f"K.sentence({json.dumps(rec)})") == (
        WHY + ": after 20 trading days only 25 of 100 prices ended inside it (80 were promised), "
        "and it got the direction right 50 percent of the time.")
    assert kx("K.sentence(null)") == WHY + "."


def test_no_page_draws_or_loads_a_range():
    js = (SITE / "kronos.js").read_text()
    assert "kronos_record.json" in js
    for gone in ("data/kronos/", "<svg", "p50", "p10", "p90"):
        assert gone not in js, gone
    v5 = (SITE / "v5.js").read_text()
    assert "Kronos model range" not in v5 and "KRONOS.mount" in v5
    app = (SITE / "app.js").read_text()
    assert "KRONOS.sentence" in app and 'href="data/kronos_record.json"' in app
    assert not re.search(r"\b(17 of 100|48 percent)\b", js + app + v5)  # counted, never typed in


def test_a_range_already_graded_stays_in_the_record_when_the_chart_drops_it(tmp_path):
    days = sessions("2026-11-02", 22)
    k = write_pages(tmp_path, [page("AAA", days[0]), page("BBB", days[0])])
    ch = chart(days, [100.0] * 22)
    first = ex.kronos_record(k, {"AAA": ch, "BBB": ch})
    later = ex.kronos_record(k, {"BBB": ch}, prev=first)  # AAA's chart file is gone
    assert later["pages"] == first["pages"] and (later["graded"], later["inside"]) == (2, 2)
