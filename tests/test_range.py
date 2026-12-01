"""Play the range: site/range.js checked against an independent Python version on real chart files."""
import json
import math
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

SITE = Path(__file__).resolve().parent.parent / "site"
TICKERS = ["ABBV", "AJG", "0700.HK"]
M32 = 0xFFFFFFFF


def fnv(s):
    h = 2166136261
    for ch in s:
        h ^= ord(ch)
        h = (h * 16777619) & M32
    return h


def mulberry(seed):
    a = seed & M32

    def nxt():
        nonlocal a
        a = (a + 0x6D2B79F5) & M32
        t = a
        t = ((t ^ (t >> 15)) * (t | 1)) & M32
        t ^= (t + (((t ^ (t >> 7)) * (t | 61)) & M32)) & M32
        return ((t ^ (t >> 14)) & M32) / 4294967296

    return nxt


def half_up(count, n):
    # Python round() is half-to-even, JS Math.round is half-up; mirror JS so exact ties agree.
    return math.floor(count / n * 100 + 0.5)


def simulate(dc, k, h, seed, n=1000):
    r = np.diff(np.log(np.asarray(dc[: k + 1], dtype=float)))
    r = r - r.mean()
    nxt = mulberry(fnv(seed))
    idx = np.array([[math.floor(nxt() * len(r)) for _ in range(h)] for _ in range(n)])
    ends = r[idx].sum(axis=1)
    start = dc[k]
    return {"p10": start * math.exp(np.percentile(ends, 10)), "p50": start * math.exp(np.percentile(ends, 50)),
            "p90": start * math.exp(np.percentile(ends, 90)), "up": half_up(int((ends > 0).sum()), n)}


def regime(dc, k):
    a = np.asarray(dc, dtype=float)
    slope = a[k - 49:k + 1].mean() / a[k - 69:k - 19].mean() - 1
    path = np.abs(np.diff(a[k - 20:k + 1])).sum()
    eff = abs(a[k] - a[k - 20]) / path if path else 0
    return "TRENDING" if abs(slope) >= 0.03 and eff >= 0.3 else "CHOPPY"


def py_summary(dc, t):
    last = len(dc) - 1
    days = [last - 20 - 15 * j for j in range(4, -1, -1)]
    rounds, hits = [], 0
    for j, k in enumerate(days):
        s = simulate(dc, k, 20, f"{t}|{j}")
        real = dc[k + 20]
        s["hit"] = s["p10"] <= real <= s["p90"]
        s["regime"] = regime(dc, k)
        hits += s["hit"]
        rounds.append(s)
    return rounds, hits


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
@pytest.mark.parametrize("t", TICKERS)
def test_range_js_matches_python(t):
    p = json.loads((SITE / "data/charts" / f"{t}.json").read_text())
    js = f"const R=require({json.dumps(str(SITE / 'range.js'))});const p=require({json.dumps(str(SITE / 'data/charts' / (t + '.json')))});" \
         f"console.log(JSON.stringify(R.summary(p.dc,{json.dumps(t)})))"
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    rounds, hits = py_summary(p["dc"], t)
    assert out["hits"] == hits and len(out["rounds"]) == 5
    for a, b in zip(out["rounds"], rounds):
        for q in ("p10", "p50", "p90"):
            assert a[q] == pytest.approx(b[q], rel=1e-9)
        assert a["hit"] == b["hit"] and a["upPct"] == b["up"] and a["regime"] == b["regime"]
    assert out["today"]["p10"] < p["dc"][-1] < out["today"]["p90"]


TIE_TICKER = "TIE3"


def tie_series(n=260):
    """Deterministic synthetic closes, rounded to 4 places; no network, no files."""
    nxt = mulberry(fnv("tie-fixture"))
    c, out = 100.0, []
    for _ in range(n):
        c *= math.exp((nxt() - 0.5) * 0.04)
        out.append(round(c, 4))
    return out


def tie_up_counts(dc, t):
    last = len(dc) - 1
    counts = []
    for j, k in enumerate([last - 20 - 15 * j for j in range(4, -1, -1)]):
        r = np.diff(np.log(np.asarray(dc[: k + 1], dtype=float)))
        r = r - r.mean()
        nxt = mulberry(fnv(f"{t}|{j}"))
        idx = np.array([[math.floor(nxt() * len(r)) for _ in range(20)] for _ in range(1000)])
        counts.append(int((r[idx].sum(axis=1) > 0).sum()))
    return counts


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_range_js_matches_python_on_rounding_tie():
    """TIE3 has a round whose up count is 485 (48.5%): JS Math.round gives 49, Python round() gives 48."""
    dc, t = tie_series(), TIE_TICKER
    counts = tie_up_counts(dc, t)
    ties = [c for c in counts if c % 10 == 5 and (c // 10) % 2 == 0]
    assert ties, counts
    assert round(ties[0] / 1000 * 100) != math.floor(ties[0] / 1000 * 100 + 0.5)
    js = f"const R=require({json.dumps(str(SITE / 'range.js'))});" \
         f"console.log(JSON.stringify(R.summary({json.dumps(dc)},{json.dumps(t)})))"
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    rounds, hits = py_summary(dc, t)
    assert out["hits"] == hits and len(out["rounds"]) == 5
    assert [r["upPct"] for r in out["rounds"]] == [half_up(c, 1000) for c in counts]
    for a, b in zip(out["rounds"], rounds):
        for q in ("p10", "p50", "p90"):
            assert a[q] == pytest.approx(b[q], rel=1e-9)
        assert a["hit"] == b["hit"] and a["upPct"] == b["up"] and a["regime"] == b["regime"]


@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_half_up_matches_js_math_round_for_all_counts():
    js = "console.log(JSON.stringify(Array.from({length:1001},(_, c)=>Math.round(c/1000*100))))"
    out = json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert out == [half_up(c, 1000) for c in range(1001)]


def test_range_copy_is_honest():
    js = (SITE / "v5.js").read_text()
    block = js[js.index("/* ---------- play the range"):js.index("/* ---------- fundamentals card")]
    text = " ".join(re.findall(r'"([^"]*)"', block)).lower()
    for w in ("buy", "sell", "target", "predict"):
        assert not re.search(r"\b" + w, text), w
    assert "Replay on past data. A range of typical moves, not a forecast. Not investment advice." in js
    for f in ("range.js", "v5.js", "style.css"):
        assert "—" not in (SITE / f).read_text() and "–" not in (SITE / f).read_text()


def test_router_closes_replays_safely():
    """The landing replay has its own handle (the old funnel owns S.hero), and route() closes every replay inside a try."""
    app, v5 = (SITE / "app.js").read_text(), (SITE / "v5.js").read_text()
    land = app[app.index("function landing()"):app.index("function spark(")]
    assert "S.hero" not in land and "S.rg = V5.hero(" in land
    route = app[app.index("function route()"):app.index("var h = location.hash", app.index("function route()"))]
    assert "try { if (window.V5) V5.closeAll(); }" in route
    assert "if (!R || !R.st) return;" in v5 and "function rgCloseAll()" in v5


def test_honesty_lines_present():
    app, v5 = (SITE / "app.js").read_text(), (SITE / "v5.js").read_text()
    assert "Not a pick." in app and "A 10th to 90th band catches about 8 in 10 by chance." in v5
