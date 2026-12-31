"""One display contract, including old JSON with only the two source figures."""
import json
import subprocess

import pandas as pd
import pytest

from scanner import record, tracker
from scripts import export_site, export_v5, prerender


def test_both_exports_and_today_keep_the_graded_sample_separate():
    ledger = pd.DataFrame([
        dict(ticker="WIN", call="Bullish", lens="swing", entry_date="2026-03-03",
             hit_20d=True, alpha_20d=.1),
        dict(ticker="GONE", call="Bullish", lens="swing", entry_date=None,
             ungradable_20d="could not be graded: no price"),
    ])
    views = export_site.lens_windows(tracker.scorecard(ledger)["by_lens"])
    cards = export_v5.report_card(ledger, 40)["lenses"]
    for block in (views, cards):
        w = block["swing"]["windows"]["20"]
        assert w["headline_hit_rate_pct"] == 50
        assert w["hit_rate_pct"] == 100 and w["graded"] == 1 and w["avg_excess_pct"] == 10
    assert views["swing"]["windows"]["20"]["hits"] == 1
    assert "50% <small>(100% without the 1 that could not be graded)</small>" in prerender.track_snapshot({"by_lens": views})
    assert "1 of 1 graded bets" in prerender.track_snapshot({"by_lens": views})


@pytest.mark.parametrize("graded,misses,count,main,note", [
    (100, 50, 1, "50%", "(100% without the 1 that could not be graded)"),
    (None, 0, 2, "0%", "(n/a without the 2 that could not be graded)"),
    (0, 0, 1, "0%", "(0% without the 1 that could not be graded)"),
    (40, 50, 2, "40%", "(50% if the 2 that could not be graded counted as misses)"),
    (52.7, None, 0, "52.7%", ""),
    (None, None, 0, "n/a", ""),
])
def test_same_headline_on_web_and_dashboard(graded, misses, count, main, note):
    args = [graded, misses, count]
    assert record.rate_display(*args) == (main, note)
    js = 'const a=require("./site/answer.js"); console.log(a.hitRate(...JSON.parse(process.argv[1])))'
    html = subprocess.check_output(["node", "-e", js, json.dumps(args)], text=True).strip()
    assert html == (f"<strong>{main}</strong> <small>{note}</small>" if note else main)
