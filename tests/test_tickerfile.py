"""Windows reserved device names (CON, PRN, AUX, NUL, COM0 to COM9, LPT0 to LPT9) as ticker file names.

Python and site/tickerfile.js must agree, and no tracked file under site/ may use a reserved name.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scanner.tickerfile import RESERVED, file_stem, ticker_from_stem
from scripts import export_v5 as v5

SITE = Path(__file__).resolve().parent.parent / "site"
CASES = {
    "CON": "CON_", "con": "con_", "CON.HK": "CON_.HK", "lpt1": "lpt1_", "COM9": "COM9_", "COM0": "COM0_", "LPT0": "LPT0_", "com0.x": "com0_.x", "COM10": "COM10",
    "CONX": "CONX", "COM": "COM", "AUX": "AUX_", "NUL": "NUL_", "PRN": "PRN_", "0700.HK": "0700.HK", "ABBV": "ABBV",
}


@pytest.mark.parametrize("t,stem", list(CASES.items()))
def test_file_stem_and_back(t, stem):
    assert file_stem(t) == stem
    assert ticker_from_stem(stem) == t


def test_reserved_set_is_complete():
    assert RESERVED == {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(10)} | {f"LPT{i}" for i in range(10)}
    for r in RESERVED:
        assert ticker_from_stem(file_stem(r)) == r


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_js_matches_python():
    tickers = list(CASES) + ["COM1.X", "lpt9", "COM0", "lpt0", "LPT10", "AAPL", "BRK.B"]
    stems = tickers + [file_stem(t) for t in tickers] + ["CON_", "CON_.HK", "X_", "_"]
    js = (f"const T=require({json.dumps(str(SITE / 'tickerfile.js'))});"
          f"console.log(JSON.stringify([{json.dumps(tickers)}.map(T.fileStem),{json.dumps(stems)}.map(T.tickerFromStem)]))")
    fwd, back = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert fwd == [file_stem(t) for t in tickers]
    assert back == [ticker_from_stem(s) for s in stems]


def test_write_charts_saves_reserved_names_safely(tmp_path):
    store = {"CON": {"t": "CON", "dc": [1, 2]}, "ABBV": {"t": "ABBV", "dc": [1, 2]}}
    stocks = {"CON": {}, "ABBV": {}}
    assert v5.write_charts(stocks, store, tmp_path) == ["ABBV", "CON"]
    d = tmp_path / "data" / "charts"
    assert sorted(f.name for f in d.iterdir()) == ["ABBV.json", "CON_.json"]
    assert json.loads((d / "CON_.json").read_text())["t"] == "CON"
    assert v5.write_charts(stocks, store, tmp_path) == ["ABBV", "CON"]  # second run: the stale cleaner keeps CON_.json
    assert (d / "CON_.json").exists()
    v5.write_charts({"ABBV": {}}, store, tmp_path)  # a ticker that is no longer called is removed
    assert sorted(f.name for f in d.iterdir()) == ["ABBV.json"]


def _stray_case(tmp_path, stray):
    d = tmp_path / "data" / "charts"
    d.mkdir(parents=True)
    (d / stray).write_text("{}")
    store = {"CON": {"t": "CON"}, "ABBV": {"t": "ABBV"}}
    v5.write_charts({"CON": {}, "ABBV": {}}, store, tmp_path)
    assert sorted(f.name for f in d.iterdir()) == ["ABBV.json", "CON_.json"]


@pytest.mark.skipif(sys.platform == "win32", reason="Windows cannot create CON.json")
def test_write_charts_removes_legacy_reserved_file(tmp_path):
    _stray_case(tmp_path, "CON.json")


@pytest.mark.parametrize("stray", ["ABBV_.json", "ABBV.old.json"])
def test_write_charts_removes_stray_names(tmp_path, stray):
    _stray_case(tmp_path, stray)


def test_no_reserved_file_names_under_site():
    bad = [str(p.relative_to(SITE)) for p in SITE.rglob("*") if p.name.split(".")[0].upper() in RESERVED]
    assert bad == []
