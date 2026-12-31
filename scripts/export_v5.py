"""v5 site data: stock pages, "what changed" diff and the lens report card.

Built only from the scan's evaluated ledger (data/picks.csv graded by scanner.tracker) and the
scan's per-ticker lookup. Writes site/data/v5.json. Nothing here is synthetic.
A stock page exists only for tickers that appear in the ledger (the scanner made a call on them).
"""
from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

from scanner import charts as charts_mod
from scanner import record, tracker
from scanner.labels import BANNED, BEARISH, BULLISH, normalize, round_price
from scanner.tickerfile import file_stem

LENSES = tracker.LENSES
DISCLAIMER = "Not investment advice."


def _plain(x):
    return x.replace("—", "-").replace("–", "-") if isinstance(x, str) else x


def _clean(v):
    return None if v is None or (isinstance(v, float) and v != v) else v


def _dstr(d) -> str:
    return str(d)[:10]


def _ledger(scan: dict) -> pd.DataFrame:
    led = pd.DataFrame(scan.get("ledger") or [])
    if led.empty:
        return led
    led["call"] = led["call"].map(normalize)
    led["lens"] = led["lens"].fillna("mispricing")
    led["d"] = led["date"].map(_dstr)
    return led


def _score(r) -> float | None:
    v = _clean(r.get("mispricing") if r.get("lens") == "mispricing" else r.get("score"))
    if v is None:
        v = _clean(r.get("score")) if r.get("lens") == "mispricing" else None
    return None if v is None else round(float(v), 1)


def diff_calls(led: pd.DataFrame) -> dict:
    """New and flipped calls on the latest logged date vs the previous logged date."""
    out = {"date": None, "previous": None, "new": [], "flipped": [], "empty": True}
    if led.empty:
        return out
    dates = sorted(led["d"].unique())
    out["date"] = dates[-1]
    if len(dates) < 2:
        return out
    out["previous"], out["empty"] = dates[-2], False
    prev = {(r.ticker, r.lens): r.call for r in led[led["d"] == dates[-2]].itertuples()}
    for r in led[led["d"] == dates[-1]].sort_values(["lens", "ticker"]).itertuples():
        old = prev.get((r.ticker, r.lens))
        if old is None:
            out["new"].append({"ticker": r.ticker, "lens": r.lens, "call": r.call})
        elif old != r.call:
            out["flipped"].append({"ticker": r.ticker, "lens": r.lens, "from": old, "to": r.call})
    return out


def report_card(led: pd.DataFrame, trading_days: int) -> dict:
    """Per lens graded count (separate bets), hit rate and average excess return, using tracker.scorecard's own math
    on hits regraded under the current cost rule."""
    sc = tracker.scorecard(tracker.regrade(led), trading_days) if not led.empty else {"by_lens": {}}
    lenses = {}
    for lens in LENSES:
        v = sc.get("by_lens", {}).get(lens, {})
        w = {}
        for h, n in tracker.HORIZONS.items():
            al = v.get(f"avg_alpha_{h}")
            w[str(n)] = {**record.rate_fields(v, h),
                         "graded": v.get(f"n_{h}", 0), "graded_calls": v.get(f"n_all_{h}", 0),
                         "avg_excess_pct": None if al is None else round(100 * al, 2)}
        lenses[lens] = {"calls": v.get("calls", 0), "windows": w}
    return {"trading_days": int(trading_days), "min_days": tracker.MIN_DAYS,
            "still_noise": trading_days < tracker.MIN_DAYS, "lenses": lenses,
            "round_trip_pct": round(100 * record.ROUND_TRIP_COST, 2)}


def _f(v, d=2):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    return round(v, d) if v == v and abs(v) != float("inf") else None


def fundamentals(row: dict | None) -> dict:
    """Valuation figures the scan already holds (Yahoo Finance fields). Missing stays None."""
    r = row or {}
    px, avg, n = round_price(r.get("price")), round_price(r.get("targetMeanPrice")), r.get("numberOfAnalystOpinions")
    gap = round(avg / px - 1, 4) if px and avg and (n or 0) > 0 else None
    pe = lambda v: v if v is not None and 0 < v < 2000 else None  # negative or absurd P/E is not meaningful
    return {"fwd_pe": pe(_f(r.get("forwardPE"), 1)), "ttm_pe": pe(_f(r.get("trailingPE"), 1)),
            "ev_ebitda": _f(r.get("enterpriseToEbitda"), 1), "consensus_gap": gap,
            "analysts": int(n) if n is not None and n == n else None, "sector": _plain(r.get("sector")),
            "mcap": _f(r.get("marketCap"), 0), "cur": r.get("currency")}


def stock_pages(led: pd.DataFrame, lookup: dict, table: dict | None = None) -> dict:
    pages = {}
    if led.empty:
        return pages
    led = tracker.regrade(led).reset_index(drop=True)
    # each graded row carries the main record's two rules, so the weekly table can follow them: "hit" (beat SPY by
    # more than a round trip) and "counted" (a separate bet, not a repeat inside a counted call's window, per lens)
    counted, pooled = set(), set()
    for lens in LENSES:
        for h, n in tracker.HORIZONS.items():
            if f"hit_{h}" not in led:
                continue
            rows = led[(led["lens"] == lens) & led[f"hit_{h}"].notna()]
            counted |= {(i, h) for i in tracker.once(rows, n).index}
            # the pool of the rate if every could-not-be-graded window were a miss, filtered as the scorecard does
            u = led[f"ungradable_{h}"].notna() if f"ungradable_{h}" in led else False
            pool = led[(led["lens"] == lens) & (led[f"hit_{h}"].notna() | u)]
            dated = pool["entry_date"].notna() if "entry_date" in pool else pd.Series(True, pool.index)
            pooled |= {(i, h) for i in tracker.once(pool[dated], n).index} | {(i, h) for i in pool[~dated].index}
    led["_i"] = led.index
    for t, g in led.groupby("ticker"):
        rec = lookup.get(t) or {}
        cur = {}
        for lens, key in (("mispricing", "mp"), ("short_term", "st"), ("swing", "sw")):
            r = rec.get(key)
            if r:
                cur[lens] = {"label": r["label"], "score": r.get("score"),
                             "reasons": [_plain(x) for x in r.get("reasons", []) if not BANNED.search(x)]}
        if "mispricing" in cur:
            cur["mispricing"]["fund_date"] = rec["mp"].get("fund_date")
        hist, graded, void = [], [], []
        for r in g.sort_values(["d", "lens"]).to_dict("records"):
            item = {"date": r["d"], "lens": r["lens"], "call": r["call"], "score": _score(r)}
            hist.append(item)
            for h, n in tracker.HORIZONS.items():
                if _clean(r.get(f"hit_{h}")) is not None:  # a miss with no price has no return and no excess
                    graded.append({"date": r["d"], "lens": r["lens"], "call": r["call"], "window": n,
                                   "stock_return": _f(r[f"ret_{h}"], 4),
                                   "excess": _f(r[f"alpha_{h}"], 4),
                                   "hit": bool(r[f"hit_{h}"]), "counted": (r["_i"], h) in counted,
                                   "counted_if_misses": (r["_i"], h) in pooled,
                                   **({"late_entry": True} if r.get("late_entry") is True else {}),
                                   **({"corrected": True} if pd.notna(r.get(f"was_{h}")) else {})})
                elif isinstance(r.get(f"ungradable_{h}"), str):  # published as could not be graded: final, not pending
                    void.append({"date": r["d"], "lens": r["lens"], "call": r["call"], "window": n,
                                 "reason": r[f"ungradable_{h}"], "counted_if_misses": (r["_i"], h) in pooled})
                elif r["call"] in (BULLISH, BEARISH):
                    if "next_evaluation" not in item:
                        item["next_evaluation"] = tracker.expected_evaluation(r, n)
                    reason = r.get(f"held_{h}")
                    if isinstance(reason, str) and reason:
                        item.setdefault("held", []).append({"window": n, "reason": reason,
                                                            "since": _clean(r.get(f"held_since_{h}"))})
        pages[t] = {"name": _plain(rec.get("n") or t), "index": rec.get("i") or _clean(g["index"].iloc[0]),
                    "sector": rec.get("s"), "price_date": rec.get("price_date"), "current": cur, "history": hist, "graded": graded,
                    "ungradable": void,
                    "fund": fundamentals((table or {}).get(t))}
    return pages


def build_v5(scan: dict, lookup: dict) -> dict:
    led = _ledger(scan)
    days = (scan.get("scorecard") or {}).get("trading_days", 0)
    return {"asof": scan.get("date"), "disclaimer": DISCLAIMER, "changes": diff_calls(led),
            "report": report_card(led, days),
            "stocks": stock_pages(led, lookup, {r["ticker"]: r for r in scan.get("table") or []})}


def write_charts(stocks: dict, store: dict, site_dir, asof: str | None = None) -> list[str]:
    """One small file per called ticker: site/data/charts/<TICKER>.json (reserved Windows names get a trailing _ on the stem, see scanner/tickerfile.py). Stale files are removed."""
    d = Path(site_dir) / "data" / "charts"
    d.mkdir(parents=True, exist_ok=True)
    done = []
    for t in sorted(stocks):
        p = store.get(t)
        if not p:
            continue
        if asof and p.get("event") and p["event"]["date"] <= asof:  # a kept older chart: that date is no longer ahead
            p = {**p, "event": None}
        (d / f"{file_stem(t)}.json").write_text(json.dumps(p, separators=(",", ":"), sort_keys=True))
        done.append(t)
    keep = {file_stem(t) + ".json" for t in done}
    for f in d.glob("*.json"):
        if f.name not in keep:
            f.unlink()
    return done


def export(scan: dict, latest: dict, site_dir, store: dict | None = None) -> dict:
    v5 = build_v5(scan, latest.get("lookup", {}))
    if store is None:
        store = {} if latest.get("sample") else charts_mod.load()
    for t in write_charts(v5["stocks"], store, site_dir, scan.get("date")):
        v5["stocks"][t]["chart"] = True
    d = Path(site_dir) / "data"
    d.mkdir(parents=True, exist_ok=True)
    (d / "v5.json").write_text(json.dumps(v5, separators=(",", ":"), sort_keys=True))
    return v5
