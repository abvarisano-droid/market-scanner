"""The weekly table's rate if every could-not-be-graded window were a miss follows the scorecard's repeat rule, and
the stock page shows the final reason of a window that could not be graded."""
import json
import re
import shutil
from pathlib import Path

import pandas as pd
import pytest

from scanner import tracker
from scripts import export_v5

ROOT = Path(__file__).resolve().parents[1]
BASE = dict(ticker="X", lens="swing", call="Bullish", entry_rule="next_close", index="x", score=50)


def scan():
    # A enters 12-01 and could not be graded; B enters 12-03, inside A's five-day window, and won.
    a = dict(BASE, date="2026-11-30", entry_date="2026-12-01", hit_5d=None, alpha_5d=None, ret_5d=None,
             ungradable_5d="could not be graded: the download lacks the close of 2026-12-04")
    b = dict(BASE, date="2026-12-02", entry_date="2026-12-03", hit_5d=True, alpha_5d=.05, ret_5d=.05,
             ungradable_5d=None)
    return {"date": "2026-12-29", "ledger": [a, b]}


def test_scorecard_counts_the_pair_as_one_bet():
    card = tracker.scorecard(pd.DataFrame(scan()["ledger"]))["by_lens"]["swing"]
    assert card["hit_rate_5d"] == 1.0 and card["hit_rate_if_misses_5d"] == 0.0


def test_export_flags_the_bets_of_the_if_misses_pool():
    stock = export_v5.build_v5(scan(), {})["stocks"]["X"]
    assert [g["counted_if_misses"] for g in stock["graded"] if g["window"] == 5] == [False]
    assert [u["counted_if_misses"] for u in stock["ungradable"] if u["window"] == 5] == [True]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_weekly_if_misses_rate_matches_the_scorecard():
    from tests.test_answer import run
    stocks = export_v5.build_v5(scan(), {})["stocks"]
    weeks = run(f'A.weekly({json.dumps(stocks)},"2026-12-29",2)')
    w, = weeks
    assert (w["bets"], w["hits"], w["ungradable"]) == (1, 1, 1)
    assert (w["bets_if_misses"], w["hits_if_misses"]) == (1, 0)  # 0%, as the scorecard; not 1 of 2
    app = (ROOT / "site" / "app.js").read_text()
    assert "100 * w.hits_if_misses / w.bets_if_misses" in app


def test_stock_history_shows_the_final_reason():
    js = (ROOT / "site" / "v5.js").read_text()
    hist = js[js.index("var hist = ORDER.filter"):js.index("var gr = s.graded.length")]
    assert re.search(r"s\.ungradable", hist) and "could not be graded" in hist
