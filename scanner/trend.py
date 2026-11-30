"""Market trend from the nightly scan: breadth by index group, new highs vs lows, sector strength and a plain regime.

Built only from the scan's own per-stock table (data/latest_scan.json), so every past scan in git history can be
rolled up the same way. Breadth = the share of stocks doing something, so one giant stock cannot hide a weak market.

A description of the market, not a forecast. Not investment advice.
"""
from __future__ import annotations

from statistics import median

US = {"S&P 500", "Nasdaq 100", "Dow Jones", "Russell 2000"}
GROUPS = ("S&P 500", "Russell 2000", "International")
NEAR = 0.01          # within 1% of the 52-week high (or low), the scan's own "at the high" rule (scanner/signals.py)
MIN_SECTOR_N = 15    # sectors with fewer stocks are left out of the ranking

RISK_ON = "Risk-on"
MIXED = "Mixed"
RISK_OFF = "Risk-off"


def _tags(r: dict) -> set:
    return set(r.get("indexes") or [r.get("index")])


def in_group(r: dict, g: str) -> bool:
    t = _tags(r)
    if g == "International":
        return not (t & US)
    if g == "US":
        return bool(t & US)
    return g in t


def _pct(rows, test) -> float | None:
    vals = [test(r) for r in rows]
    vals = [v for v in vals if v is not None]
    return round(100 * sum(vals) / len(vals), 1) if vals else None


def _med(rows, k) -> float | None:
    v = [r[k] for r in rows if isinstance(r.get(k), (int, float))]
    return round(100 * median(v), 2) if v else None


def breadth(rows: list[dict]) -> dict:
    hi = _pct(rows, lambda r: None if r.get("pct_from_high") is None else r["pct_from_high"] >= -NEAR)
    lo = _pct(rows, lambda r: None if r.get("pct_from_low") is None else r["pct_from_low"] <= NEAR)
    return {
        "n": len(rows),
        "above_200": _pct(rows, lambda r: r.get("above_200dma")),
        "near_high": hi,
        "near_low": lo,
        "net_highs": round(hi - lo, 1) if hi is not None and lo is not None else None,
        "up_1d": _pct(rows, lambda r: None if r.get("chg_1d") is None else r["chg_1d"] > 0),
        "up_1m": _pct(rows, lambda r: None if r.get("chg_1m") is None else r["chg_1m"] > 0),
        "median_1m": _med(rows, "chg_1m"),
        "median_3m": _med(rows, "chg_3m"),
    }


def regime(b: dict) -> str:
    """Plain label from US breadth: most stocks above their 200-day average with more new highs than lows, or the
    reverse. Anything in between is Mixed."""
    a, n = b.get("above_200"), b.get("net_highs")
    if a is None or n is None:
        return MIXED
    if a >= 60 and n >= 0:
        return RISK_ON
    if a <= 40 and n <= 0:
        return RISK_OFF
    return MIXED


def sectors(rows: list[dict]) -> list[dict]:
    by = {}
    for r in rows:
        if r.get("sector"):
            by.setdefault(r["sector"], []).append(r)
    out = [{"sector": s, **{k: v for k, v in breadth(rs).items() if k in ("n", "above_200", "median_1m", "median_3m")}}
           for s, rs in by.items() if len(rs) >= MIN_SECTOR_N]
    return sorted(out, key=lambda x: (x["median_3m"] is None, -(x["median_3m"] or 0)))


def build(scan: dict) -> dict:
    table = scan.get("table") or []
    groups = {g: breadth([r for r in table if in_group(r, g)]) for g in GROUPS}
    us = breadth([r for r in table if in_group(r, "US")])
    idx = {i["name"]: i for i in scan.get("indexes") or []}
    spx = idx.get("S&P 500") or {}
    return {"date": scan.get("date"), "regime": regime(us), "us": us, "groups": groups,
            "sectors": sectors([r for r in table if in_group(r, "US")]),
            "indexes": scan.get("indexes") or [], "spx_level": spx.get("level"), "spx_chg_1m": spx.get("chg_1m")}


def history_row(t: dict) -> dict:
    """The flat row kept per scan date in data/trend_log.csv."""
    g = t["groups"]
    return {"date": t["date"], "regime": t["regime"], "us_above_200": t["us"]["above_200"],
            "us_net_highs": t["us"]["net_highs"], "us_up_1m": t["us"]["up_1m"],
            "sp500_above_200": g["S&P 500"]["above_200"], "r2k_above_200": g["Russell 2000"]["above_200"],
            "intl_above_200": g["International"]["above_200"], "sp500_net_highs": g["S&P 500"]["net_highs"],
            "r2k_net_highs": g["Russell 2000"]["net_highs"],
            "spx_level": round(t["spx_level"], 2) if isinstance(t["spx_level"], (int, float)) else None}


def read_out(history: list[dict], lookback: int = 10) -> dict:
    """Direction and divergence over the last `lookback` scans: is breadth improving or fading, and does the
    S&P 500 level agree with what most stocks are doing?"""
    rows = [h for h in history if h.get("us_above_200") is not None]
    if len(rows) < 2:
        return {"direction": None, "change": None, "divergence": None, "lookback": 0}
    old, new = rows[max(0, len(rows) - 1 - lookback)], rows[-1]
    chg = round(new["us_above_200"] - old["us_above_200"], 1)
    direction = "improving" if chg >= 3 else "fading" if chg <= -3 else "flat"
    div = None
    if old.get("spx_level") and new.get("spx_level"):
        spx = new["spx_level"] / old["spx_level"] - 1
        if spx > 0.01 and chg <= -3:
            div = "S&P 500 up while fewer stocks hold their 200-day average: a narrow market"
        elif spx < -0.01 and chg >= 3:
            div = "S&P 500 down while more stocks hold their 200-day average: improving underneath"
    return {"direction": direction, "change": chg, "divergence": div, "lookback": len(rows) - 1 - rows.index(old),
            "since": old["date"]}
