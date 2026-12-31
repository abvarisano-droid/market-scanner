"""Turn the engine's latest scan (data/latest_scan.json) into the files the static site reads:
site/data/latest.json, site/data/summary.json (latest minus the heavy lookup, for the home page) and site/data/track.json.

Live:    python scripts/export_site.py
Sample:  python scripts/export_site.py --sample   (synthetic data, labeled "Sample data")

No network. The scan already holds the prices summary, scores and graded ledger.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402

from scanner import calllog, longterm, pipeline, record, tracker, universe, valuation  # noqa: E402
from scanner import technical as tech_rules  # noqa: E402
from scanner.tracker import trading_day_after  # noqa: E402
from scanner.tickerfile import file_stem  # noqa: E402
from scanner.labels import BANNED, BEARISH, BULLISH, NEUTRAL, normalize, round_price  # noqa: E402

BULL_AT = 35  # mispricing score that counts as Bullish / Bearish (before news adjustment)
SAMPLE_NOTE = "Sample data. Synthetic prices, replaced by the first real daily scan. Graded results are illustrative only."
DISCLAIMER = "Not investment advice."
ROUND_TRIP_PCT = round(100 * record.ROUND_TRIP_COST, 2)  # a hit must beat SPY by more than this (scanner/record.py)
TOP_REASONS = 3


def plain(x):
    """Strip dash characters from text going to the site."""
    return x.replace("—", "-").replace("–", "-") if isinstance(x, str) else x


def num(x, d=2):
    return None if x is None or (isinstance(x, float) and x != x) else round(float(x), d)


def mp_label(score) -> str:
    return BULLISH if score >= BULL_AT else BEARISH if score <= -BULL_AT else NEUTRAL


def _name(t, rec):
    return plain(rec.get("shortName") or t)


def _tech_rows(scan, hz, table):
    h = scan["technical"]["horizons"][hz]
    def row(r):
        m = table.get(r["ticker"], {})
        return {"ticker": r["ticker"], "name": _name(r["ticker"], m), "sector": plain(m.get("sector") or ""),
                "index": m.get("index"), "price_date": m.get("price_date"), "close": round_price(m.get("price")), "score": r["score"], "bar": r["score"],
                "label": r["label"], "reasons": [plain(x) for x in r["reasons"]]}
    return {"counts": h["counts"], "top_bull": [row(r) for r in h["top_bull"]],
            "top_bear": [row(r) for r in h["top_bear"]]}


def _mispricing_rows(scan, table):
    picks = [p for p in scan["picks"] if p.get("lens", "mispricing") == "mispricing"]
    def row(p):
        reasons = [plain(x) for x in (p.get("valuation_reasons") or [])[:TOP_REASONS]]
        thesis = plain(p.get("thesis") or "")
        ok_thesis = thesis and not BANNED.search(thesis)
        if not reasons and ok_thesis:
            reasons = [thesis[:200]]
        return {"ticker": p["ticker"], "name": _name(p["ticker"], p), "sector": plain(p.get("sector") or ""),
                "index": p.get("index"), "price_date": p.get("price_date"), "close": round_price(p.get("price")), "score": p["mispricing"],
                "bar": round((p["mispricing"] + 100) / 2, 1), "label": normalize(p["call"]),
                "confidence": p.get("confidence"), "fund_date": p.get("fund_date"), "reasons": reasons,
                "thesis": thesis[:400] if ok_thesis and p.get("source") == "ai" else ""}
    rows = [row(p) for p in picks]
    bull = sorted((r for r in rows if r["label"] == BULLISH), key=lambda r: -r["score"])
    bear = sorted((r for r in rows if r["label"] == BEARISH), key=lambda r: r["score"])
    scored = [t["mispricing"] for t in table.values() if (t.get("coverage") or 0) >= 0.4 and t.get("mispricing") is not None]
    counts = {BULLISH: sum(s >= BULL_AT for s in scored), BEARISH: sum(s <= -BULL_AT for s in scored)}
    counts[NEUTRAL] = len(scored) - counts[BULLISH] - counts[BEARISH]
    return {"counts": counts, "top_bull": bull, "top_bear": bear}


def _spy_ret(spark, n):
    return float(spark[-1] / spark[-1 - n] - 1) if len(spark) > n and spark[-1 - n] else None


def _sectors(scan, table, lookup):
    """Per sector: mean 1 week and 1 month move minus SPY's, plus Bullish and Bearish call counts per view."""
    spy = scan.get("spy_spark") or []
    r1w, r1m = _spy_ret(spy, 5), _spy_ret(spy, 21)
    groups = {}
    for t, m in table.items():
        if m.get("sector"):
            groups.setdefault(plain(m["sector"]), []).append(m)

    def rel(vals, ref):
        vals = [v for v in vals if v is not None and v == v]
        return None if ref is None or not vals else round(sum(vals) / len(vals) - ref, 4)

    out = []
    for name, ms in groups.items():
        calls = {k: {BULLISH: 0, BEARISH: 0} for k in ("mispricing", "short_term", "swing")}
        for m in ms:
            row = lookup.get(m["ticker"], {})
            for k, key in (("mispricing", "mp"), ("short_term", "st"), ("swing", "sw")):
                lab = (row.get(key) or {}).get("label")
                if lab in (BULLISH, BEARISH):
                    calls[k][lab] += 1
        out.append({"name": name, "n": len(ms), "rel_1w": rel([m.get("chg_5d") for m in ms], r1w),
                    "rel_1m": rel([m.get("chg_1m") for m in ms], r1m),
                    "bullish": calls["mispricing"][BULLISH], "bearish": calls["mispricing"][BEARISH], "calls": calls})
    out.sort(key=lambda x: (x["rel_1m"] is None, -(x["rel_1m"] or 0), x["name"]))
    return out


def build_latest(scan: dict, sample: bool) -> dict:
    table = {r["ticker"]: r for r in scan["table"]}
    tech = scan["technical"]
    lookup = {}
    for t, spark in tech["spark"].items():
        m = table.get(t)
        if not m:
            continue
        c = round_price(m.get("price"))
        if c is None and spark:  # no usable last close: fall back to the last point of the sparkline
            c = round_price(spark[-1])
        row = {"n": _name(t, m), "s": plain(m.get("sector") or ""), "i": m.get("index"),
               "c": c, "price_date": m.get("price_date"), "cur": m.get("currency") or None, "spark": spark}
        if num(m.get("marketCap"), 0):
            row["mc"] = num(m["marketCap"], 0)
        if len(m.get("indexes") or []) > 1:
            row["ix"] = m["indexes"]
        if m.get("mispricing") is not None:
            row["mp"] = {"score": m["mispricing"], "label": mp_label(m["mispricing"]), "fund_date": m.get("fund_date"),
                         "reasons": [plain(x) for x in (m.get("valuation_reasons") or [])[:TOP_REASONS]]}
        for key, hz in (("st", "short_term"), ("sw", "swing")):
            r = tech["scores"][hz].get(t)
            if r:
                row[key] = {"score": r["score"], "label": r["label"], "reasons": [plain(x) for x in r["reasons"]]}
        lookup[t] = row
    return {"asof": scan["date"], "sample": sample, "banner": SAMPLE_NOTE if sample else "",
            "disclaimer": DISCLAIMER, "funnel": scan["funnel"],
            "incomplete": scan.get("incomplete") or None,  # older scans have no price counts: never marked
            "dropped_baskets": [{"name": d["name"], "date": scan["date"]} for d in scan.get("dropped_baskets") or []], "dropped": scan["funnel"]["dropped"],
            "universe_fallbacks": [{"name": d["name"], "source": d.get("source"), "count": d.get("count"),
                                    "asof": d.get("asof") or None, "stale": bool(d.get("stale")), "date": scan["date"]}
                                   for d in scan.get("universe_fallbacks") or []],
            "indexes": [{"name": i["name"], "chg_1d": num(i["chg_1d"], 4), "chg_1m": num(i["chg_1m"], 4)}
                        for i in scan["indexes"]],
            "horizons": {"mispricing": _mispricing_rows(scan, table),
                         "short_term": _tech_rows(scan, "short_term", table),
                         "swing": _tech_rows(scan, "swing", table)},
            "sectors": _sectors(scan, table, lookup),
            "lookup": lookup, "spy_spark": scan.get("spy_spark", []), "ungraded_overdue": overdue_ungraded(scan),
            "russell_asof": None if sample else russell_asof(scan)}


def russell_asof(scan: dict) -> str | None:
    """The as-of date of the Russell 2000 list the scan used, shown beside the scan date wherever freshness is claimed:
    the saved list's date on a fallback night, else the cache the live pull just wrote. None when it was not scanned."""
    name = "Russell 2000"
    if any(d.get("name") == name for d in scan.get("dropped_baskets") or []):
        return None
    for d in scan.get("universe_fallbacks") or []:
        if d.get("name") == name:
            return d.get("asof") or None
    return universe.read_russell_cache()[0] or None


def first_grades(first_logged: str | None, entry: str | None = None) -> dict:
    """Expected window ends, counted from the entry close."""
    if not first_logged:
        return {}
    entry = entry or trading_day_after(first_logged, 1)
    return {str(n): trading_day_after(entry, n) for n in tracker.HORIZONS.values()}


OVERDUE_SLACK = 5  # sessions past a window's expected close before a missing grade counts as overdue (foreign holidays lag a day or two)


def overdue_ungraded(scan: dict) -> int:
    """Bullish or Bearish calls with a 5, 20 or 60 day window that closed more than OVERDUE_SLACK sessions ago on the
    stock exchange calendar and still has no grade (and no "could not be graded"): a price that is late, a window held for a
    price problem (held_calls), or a stock without a price that is not yet taken for stopped (tracker._grade_stopped).
    A call counts once, however many of its windows wait."""
    asof, n = str(scan.get("date") or "")[:10], 0
    if not asof:
        return 0
    for r in scan.get("ledger") or []:
        if normalize(r.get("call")) not in (BULLISH, BEARISH):
            continue
        if any(r.get(f"hit_{h}") is None and not r.get(f"ungradable_{h}")
               and (end := tracker.expected_evaluation(r, w + OVERDUE_SLACK)) and end <= asof
               for h, w in tracker.HORIZONS.items()):
            n += 1
    return n


def held_calls(led: pd.DataFrame) -> list[dict]:
    """Every window held for a price problem, with its ticker, reason and the first night it was held."""
    out = []
    for r in led.to_dict("records"):
        for h, n in tracker.HORIZONS.items():
            reason = r.get(f"held_{h}")
            if isinstance(reason, str) and reason:
                out.append({"ticker": r["ticker"], "date": str(r["date"])[:10], "lens": r.get("lens") or "mispricing",
                            "window": n, "reason": reason, "since": r.get(f"held_since_{h}"),
                            "expected": tracker.expected_evaluation(r, n)})
    return sorted(out, key=lambda c: (c["since"] or "", c["ticker"], c["window"]))


def ungradable_calls(led: pd.DataFrame) -> list[dict]:
    """Every window published as could not be graded. Counted on its own, never a win."""
    out = []
    for r in led.to_dict("records"):
        for h, n in tracker.HORIZONS.items():
            text = r.get(f"ungradable_{h}")
            if isinstance(text, str) and text:
                out.append({"ticker": r["ticker"], "date": str(r["date"])[:10], "lens": r.get("lens") or "mispricing",
                            "window": n, "state": text})
    return sorted(out, key=lambda c: (c["date"], c["ticker"], c["window"]))


def correction() -> dict | None:
    """When the counting rule changed and the old swing 20 day figure, read from the last snapshot under the old rule."""
    f = ROOT / "data" / "snapshots" / "2026-W53.json"
    if not f.exists():
        return None
    old = json.loads(f.read_text())["by_lens"]["swing"]["windows"]["20"]
    return {"date": record.RULE_DATE, "old_hit_rate_pct": old["hit_rate_pct"], "old_graded": old["graded"]}


def lens_windows(by_lens: dict) -> dict:
    """The per-lens window figures the Track record page reads, from a scorecard's by_lens."""
    out = {}
    for lens, v in by_lens.items():
        out[lens] = {"calls": v.get("calls", 0),
                     "windows": {str(n): {**record.rate_fields(v, h),
                                          "avg_excess_pct": None if f"avg_alpha_{h}" not in v else round(100 * v[f"avg_alpha_{h}"], 2),
                                          "graded": v.get(f"n_{h}", 0),  # separate bets
                                          "graded_calls": v.get(f"n_all_{h}", 0),
                                          **record.interval_pct(v.get(f"hit_rate_{h}"), v.get(f"n_{h}", 0))}
                                 for h, n in tracker.HORIZONS.items()}}
    return out


def timing(r: dict, pub: dict) -> dict:
    """The marks one call carries on the Track record page, {} for none.

    late: published after the close it is graded from, with both times in UTC (published_from "scan_run" is a lower bound).
    time_unknown: it has an entry, but the publishing time or the close of its exchange is not known.
    prices_of: it was built on the closes of an earlier day (tracker.OLD_PRICES)."""
    out, utc = {}, lambda t: t.strftime("%Y-%m-%dT%H:%MZ")
    late, entry = r.get("published_late"), r.get("entry_date")
    close, at = tracker.entry_close_utc(r["ticker"], entry), pub.get(tracker.pub_key(r))
    if late is not None and pd.notna(late) and bool(late):
        out["late"] = {"published": utc(at[0]) if at else None, "published_from": at[1] if at else None,
                       "entry_close": utc(close) if close is not None else None}
    elif (late is None or pd.isna(late)) and entry is not None and pd.notna(entry):
        out["time_unknown"] = True
    day = tracker.OLD_PRICES.get(str(r["date"])[:10])
    if day:
        out["prices_of"] = day
    return out


def late_block(led: pd.DataFrame, sc: dict, pub: dict) -> dict:
    """What the page says beside the hit rates: how many calls carry the mark, that they count, and every figure with and
    without them. Computed from the ledger at each export."""
    rows = [(r, timing(r, pub)) for r in led.to_dict("records")]
    clean, late = sc["without_published_late"], [r for r, t in rows if "late" in t]

    def windows(v):  # all three views together
        return lens_windows({"all": v})["all"]["windows"]

    def graded_late(lens=None):  # {window: marked calls that have a grade}
        return {str(n): sum(pd.notna(r.get(f"hit_{h}")) for r in late if lens in (None, r.get("lens")))
                for h, n in tracker.HORIZONS.items()}

    listed = [{"ticker": r["ticker"], "date": str(r["date"])[:10], "lens": r.get("lens") or "mispricing", **t}
              for r, t in rows if "late" in t or "time_unknown" in t]
    old = {}
    for r, t in rows:
        if "prices_of" in t:
            old.setdefault((str(r["date"])[:10], t["prices_of"]), set()).add((r["ticker"], r.get("lens")))
    no_entry = sum(r.get("entry_date") is None or pd.isna(r.get("entry_date")) for r, _ in rows)
    return {"marked": len(late), "time_unknown": sum("time_unknown" in t for _, t in rows), "no_entry_yet": no_entry,
            "rule": "published after the close of its own entry session on its own exchange",
            "all_views": {"with": windows(sc), "without": windows(clean)},
            "graded_marked": {"all": graded_late(), **{k: graded_late(k) for k in tracker.LENSES}},
            "without": {"calls": clean["total_picks"], "by_lens": lens_windows(clean.get("by_lens", {}))},
            "old_prices": [{"date": d, "prices_of": p, "calls": len(v), "tickers": sorted({t for t, _ in v})}
                           for (d, p), v in sorted(old.items())],
            "calls": sorted(listed, key=lambda c: (c["date"], c["ticker"], c["lens"]), reverse=True)}


def repeat_rows(led: pd.DataFrame) -> set:
    """{(row position, window column)} of the graded calls left out of their view's card as a repeat of a call already
    counted (tracker.once per view, the rule the scorecard's by_lens uses). Display only: no grade changes."""
    out = set()
    if not len(led) or "lens" not in led:
        return out
    df = led.reset_index(drop=True)
    for lens in tracker.LENSES:
        for h, n in tracker.HORIZONS.items():
            if f"hit_{h}" not in df:
                continue
            sub = df[(df["lens"] == lens) & df[f"hit_{h}"].notna()]
            if len(sub) and {"ticker", "call", "entry_date"} <= set(sub.columns):
                out |= {(i, h) for i in set(sub.index) - set(tracker.once(sub, n).index)}
    return out


def corrections_block(led: pd.DataFrame) -> list[dict]:
    """Every listed correction that applies to the ledger (tracker.corrected): the published grade, the right one, why
    and since when."""
    out = []
    for c in tracker.load_corrections():
        was = led.get(f"was_{c['window']}")
        hit = was is not None and bool(((led["ticker"] == c["ticker"]) & (led["lens"] == c["lens"])
                                        & (led["date"].astype(str).str[:10] == c["date"]) & was.notna()).any())
        if hit:
            out.append({"date": c["date"], "ticker": c["ticker"], "lens": c["lens"], "window": int(c["window"][:-1]),
                        "old_excess_pct": round(100 * c["old_excess"], 2), "old_hit": record.is_hit(c["old_excess"]),
                        "new_excess_pct": round(100 * c["new_excess"], 2), "new_hit": record.is_hit(c["new_excess"]),
                        "reason": c["reason"], "approved_on": c["approved_on"]})
    return out


def late_unchecked(led: pd.DataFrame) -> list[dict]:
    """Grades that started late (late_entry) and have no listed correction: the page names them."""
    out = []
    for r in led.to_dict("records"):
        if r.get("late_entry") is not True:
            continue
        out += [{"ticker": r["ticker"], "date": str(r["date"])[:10], "lens": r.get("lens") or "mispricing", "window": n}
                for h, n in tracker.HORIZONS.items() if pd.notna(r.get(f"hit_{h}")) and pd.isna(r.get(f"was_{h}"))]
    return out


def build_track(scan: dict, sample: bool) -> dict:
    led = tracker.regrade(pd.DataFrame(scan["ledger"]))
    pub = {}
    if len(led) and not sample:  # a time read from git since the scan replaces the scan's own, so mark again when any is known
        try:
            pub = tracker.load_published()
            if pub or "published_late" not in led:
                led = tracker.mark_published_late(led, pub)
        except (OSError, ValueError, KeyError) as exc:  # derived data: the record shown never depends on it
            print(f"published_late marks skipped ({exc})", file=sys.stderr)
    # the record is rebuilt from the ledger's excess returns under the current rules (cost and repeats), not copied
    # from a scorecard stored under older ones; only the day count comes from the scan. With no ledger rows there is
    # nothing to rebuild, so the stored scorecard is passed through as it is.
    stored = scan.get("scorecard") or {}
    days = stored.get("trading_days", 0)
    sc = tracker.scorecard(led, days) if len(led) else stored
    first = led.sort_values("date", kind="stable").iloc[0] if len(led) else None
    first_logged = str(first["date"])[:10] if first is not None else None
    entry = tracker.expected_entry(first) if first is not None else None
    graded, pending, no_grade = [], 0, 0
    led = led.reset_index(drop=True)
    repeats = repeat_rows(led)
    for pos, r in enumerate(led.to_dict("records")):
        done = [(h, n) for h, n in tracker.HORIZONS.items() if pd.notna(r.get(f"hit_{h}"))]
        if not done:
            void = any(isinstance(r.get(f"ungradable_{h}"), str) for h in tracker.HORIZONS)
            no_grade += void  # could not be graded in any window: neither pending nor graded
            pending += not void
            continue
        h, n = done[-1]
        graded.append({"ticker": r["ticker"], "date": str(r["date"])[:10], "lens": r.get("lens") or "mispricing",
                       "label": normalize(r["call"]), "window": n, "stock_return": num(r[f"ret_{h}"], 4),  # None: a miss with no price
                       "excess": num(r[f"alpha_{h}"], 4), **({"late_entry": True} if r.get("late_entry") is True else {}),
                       "hit": bool(r[f"hit_{h}"]), **({"repeat": True} if (pos, h) in repeats else {}),  # the grade, for display
                       **({} if sample else timing(r, pub))})
    graded.sort(key=lambda g: (g["date"], g["ticker"]))
    fresh = tracker.scorecard(pd.DataFrame(), days)  # status and note from the current threshold (tracker.MIN_DAYS)
    by_lens = lens_windows(sc.get("by_lens", {}))
    # The page shows by_lens, every call. Ashton, 2026-12-29: calls published after their own entry close stay in the score
    # and are marked, with the figures without them beside it.
    published_late = None if sample or "without_published_late" not in sc else late_block(led, sc, pub)
    log = {"rows": len(led), "head": None, "verified": None}
    if not sample and tracker.LEDGER.exists():
        v = calllog.verify(tracker.LEDGER.read_text(encoding="utf-8"), tracker.COLS)
        log.update(rows=v["n"], head=v["head"], verified=v["ok"])
    return {"asof": scan["date"], "sample": sample, "banner": SAMPLE_NOTE if sample else "",
            "status": fresh["status"], "trading_days": days, "min_days": tracker.MIN_DAYS,
            "note": re.sub(r"\b1 trading days\b", "1 trading day", plain(fresh["note"])), "entry_rule": "first close after the signal on a day when both the stock and the S&P 500 closed",
            "windows": list(tracker.HORIZONS.values()), "by_lens": by_lens,
            "first_logged": first_logged,
            "first_grades": first_grades(first_logged, entry), "interval": "95% Wilson interval", "log": log,
            "calls_logged": len(led), "pending": pending, "could_not_grade": no_grade, "graded": graded[-300:], "disclaimer": DISCLAIMER,
            "round_trip_pct": ROUND_TRIP_PCT, "ungraded_overdue": overdue_ungraded(scan), "published_late": published_late,
            "held": held_calls(led), "ungradable": ungradable_calls(led), "hold_sessions": tracker.HOLD_SESSIONS,
            "rule_version": record.RULE_VERSION, "correction": None if sample else correction(),
            "corrections": [] if sample else corrections_block(led),
            "late_unchecked": [] if sample else late_unchecked(led)}


KRONOS_AIM_PCT = 80  # a 10th to 90th percentile band aims to hold 8 in 10


def kronos_record(kronos_dir, charts: dict, prev: dict | None = None) -> dict:
    """The real record of the Kronos ranges on the stock pages, from the stored range files and the stored chart closes.

    A range ends on the horizon-th real session of the stock's own chart after its base date (not the model's
    calendar guess). The real return is the chart close that day over the chart close on the base date, both from
    the same file, so adjustments match; a missing or bad close gives no return and no grade. Graded: ended ranges
    with a real return. Inside: those whose real return lies within the range's 10th to 90th percentile at its end."""
    out = {"window": 20, "aim_pct": KRONOS_AIM_PCT, "graded": 0, "inside": 0, "pages": {}}
    idx = Path(kronos_dir) / "index.json"
    pages = json.loads(idx.read_text()).get("pages", {}) if idx.exists() else {}

    def good(v):
        return isinstance(v, (int, float)) and math.isfinite(v) and v > 0

    for t in sorted(pages):
        f = Path(kronos_dir) / f"{file_stem(t)}.json"
        ch = charts.get(t)
        if not f.exists() or not ch:
            continue
        d = json.loads(f.read_text())
        asof, m = d.get("asof"), int(d.get("horizon") or 0)
        if not asof or m < 1 or len(d.get("p50") or []) != m or not good(d.get("base")):
            continue
        d0 = date.fromisoformat(ch["d0"])
        start = int(ch.get("daily_from") or 0)
        days = [(d0 + timedelta(days=int(ch["x"][i]))).isoformat() for i in range(start, len(ch["x"]))]
        if not days or asof < days[0]:
            continue  # the base date lies before the daily candles: sessions cannot be counted
        after = [i for i, s in enumerate(days) if s > asof]
        if len(after) < m:
            continue  # still running
        end = after[m - 1]
        closes = ch["c"][start:]
        b = [i for i, s in enumerate(days) if s == asof]
        real = None
        if b and good(closes[b[0]]) and good(closes[end]):
            real = closes[end] / closes[b[0]] - 1
        lo, hi = d["p10"][m - 1] / d["base"] - 1, d["p90"][m - 1] / d["base"] - 1
        inside = None if real is None else bool(lo <= real <= hi)
        out["pages"][t] = {"asof": asof, "end": days[end], "mid": round(d["p50"][m - 1] / d["base"] - 1, 4),
                           "real": None if real is None else round(real, 4), "inside": inside}
        out["window"] = m
    # a result already on record stays when the chart can no longer show it (file gone, base date out of the daily candles)
    for t, e in (prev or {}).get("pages", {}).items():
        if e.get("real") is not None and pages.get(t) == e.get("asof") and (out["pages"].get(t) or {}).get("real") is None:
            out["pages"][t] = e
    out["graded"] = sum(e["inside"] is not None for e in out["pages"].values())
    out["inside"] = sum(e["inside"] is True for e in out["pages"].values())
    return out


def build_method() -> dict:
    """Every threshold the How it works page shows, read from the code constants (no network)."""
    import numpy as np
    n = 300
    close = pd.Series(np.linspace(50, 100, n))
    df = pd.DataFrame({"date": pd.date_range("2024-01-01", periods=n).strftime("%Y-%m-%d"), "close": close,
                       "volume": 1e6})
    def w(rules):
        return [[r.__name__.replace("rule_", ""), x.weight] for r, x in rules]
    short = [(tech_rules.rule_ma20, tech_rules.rule_ma20(close)), (tech_rules.rule_momentum, tech_rules.rule_momentum(close)),
             (tech_rules.rule_rsi, tech_rules.rule_rsi(close)), (tech_rules.rule_volume, tech_rules.rule_volume(df))]
    swing = [(tech_rules.rule_ma50, tech_rules.rule_ma50(close)), (tech_rules.rule_ma200, tech_rules.rule_ma200(close)),
             (tech_rules.rule_slope, tech_rules.rule_slope(close)), (tech_rules.rule_rs, tech_rules.rule_rs(close, close)),
             (tech_rules.rule_high52, tech_rules.rule_high52(close))]
    return {
        "universe": {"live": list(universe.WIKI), "baskets": {k: len(v) for k, v in universe.FALLBACK.items() if k not in universe.WIKI},
                     "benchmark": universe.BENCHMARK, "index_levels": len(universe.INDEXES),
                     "russell": {"source": "iShares IWM holdings", "min_equities": universe.MIN_RUSSELL}},
        "funnel": {"min_bars": tech_rules.MIN_BARS, "stale_days": tech_rules.STALE_DAYS,
                   "min_dollar_vol": tech_rules.MIN_DOLLAR_VOL, "top_n": tech_rules.TOP_N,
                   "min_coverage_pct": round(pipeline.MIN_COVERAGE * 100), "mp_top": pipeline.TOP_N, "mp_low": pipeline.TOP_N // 2},
        "mispricing": {"weights_pct": {k: round(v * 100) for k, v in valuation.WEIGHTS.items()},
                       "value": [m for m, _ in valuation.VALUE_METRICS], "quality": [m for m, _ in valuation.QUALITY_METRICS],
                       "call_at": BULL_AT},
        "technical": {"bull_at": tech_rules.BULL, "bear_at": tech_rules.BEAR, "min_short": tech_rules.MIN_SHORT,
                      "min_swing": tech_rules.MIN_SWING,
                      "short_weights_pct": {n_: round(x * 100) for n_, x in w(short)},
                      "swing_weights_pct": {n_: round(x * 100) for n_, x in w(swing)}},
        "grading": {"windows": list(tracker.HORIZONS.values()), "min_days": tracker.MIN_DAYS, "round_trip_pct": ROUND_TRIP_PCT},
        "longterm": {"rules": [lab for _, lab, _ in longterm.RULES]},
    }


def build_summary(latest: dict) -> dict:
    """Everything the home page needs, without the heavy per-ticker lookup (site/data/summary.json)."""
    out = {k: v for k, v in latest.items() if k not in ("lookup", "spy_spark")}
    out["lookup_n"] = len(latest.get("lookup", {}))
    return out


def export(scan: dict, site_dir, sample=False):
    if not scan.get("ledger") and scan.get("last_ledger"):
        raise ValueError("Grading failed. Refusing to replace the public track record with an empty one.")
    latest, tr = build_latest(scan, sample), build_track(scan, sample)
    from scanner import charts as charts_mod
    store = {} if sample else charts_mod.load()  # 3 year candles for called tickers, written by the scan
    called = {r["ticker"] for r in scan.get("ledger") or []}
    for t, row in latest["lookup"].items():
        if t in store and t in called:
            row["ch"] = 1  # lookup reserves the chart box up front (no layout shift)
    d = Path(site_dir) / "data"
    d.mkdir(parents=True, exist_ok=True)
    (d / "latest.json").write_text(json.dumps(latest, separators=(",", ":"), sort_keys=True))
    (d / "summary.json").write_text(json.dumps(build_summary(latest), separators=(",", ":"), sort_keys=True))
    (d / "track.json").write_text(json.dumps(tr, indent=1, sort_keys=True))
    (d / "method.json").write_text(json.dumps(build_method(), indent=1, sort_keys=True))
    from scripts import export_v5; export_v5.export(scan, latest, site_dir, store)  # v5 data: stock pages, changes, report card
    rec = d / "kronos_record.json"
    prev = json.loads(rec.read_text()) if rec.exists() else None
    rec.write_text(json.dumps(kronos_record(d / "kronos", store, prev), separators=(",", ":"), sort_keys=True))
    from scripts import prerender
    if (Path(site_dir) / "index.html").exists():
        prerender.run(site_dir)  # refresh the static Today shell from the files just written
    return latest, tr


def make_sample(tmp: Path) -> dict:
    """Run the real engine on synthetic data, then back-date the calls so the track record has rows."""
    from unittest import mock

    from scanner import data, pipeline, universe
    from tests.fixtures import synthetic as syn

    with mock.patch.object(tracker, "LEDGER", tmp / "picks.csv"), mock.patch.object(pipeline, "LATEST", tmp / "latest_scan.json"), \
            mock.patch.object(pipeline, "ROOT", tmp), mock.patch.object(data, "prices", syn.fake_prices), \
            mock.patch.object(data, "fundamentals", syn.fake_fund), mock.patch.object(data, "news", syn.fake_news), \
            mock.patch.object(data, "earnings_dates", lambda t: []), \
            mock.patch.object(pipeline, "_now", lambda: pd.Timestamp(f"{syn.END} 21:40", tz="UTC").to_pydatetime()), \
            mock.patch.dict("os.environ", {"SCAN_SESSION": ""}), \
            mock.patch.object(universe, "russell_constituents", lambda live=True: ["AAPL", "MSFT"] + [f"RUT{i:03d}" for i in range(400)]), \
            mock.patch.dict("os.environ", {"ANTHROPIC_API_KEY": ""}):
        res = pipeline.run(live_constituents=False)
        led = tracker.load()
        bars = pd.bdate_range(end=syn.END, periods=300)
        led["date"] = [bars[-13 + (i % 12)] for i in range(len(led))]  # spread over the last 12 trading days
        hist = {t: d["Close"] for t, d in syn.fake_prices(list(led.ticker.unique()) + ["SPY"]).items()}
        ev = tracker.evaluate(led, hist, hist["SPY"])
        res["scorecard"] = tracker.scorecard(ev, tracker.trading_days(led, hist["SPY"]))
        res["ledger"] = pipeline._clean_records(ev)
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", default=str(ROOT / "data" / "latest_scan.json"))
    ap.add_argument("--site-dir", default=str(ROOT / "site"))
    ap.add_argument("--sample", action="store_true")
    a = ap.parse_args()
    if a.sample:
        with tempfile.TemporaryDirectory() as t:
            scan = make_sample(Path(t))
    else:
        scan = json.loads(Path(a.scan).read_text())
    lat, tr = export(scan, a.site_dir, a.sample)
    print("exported", lat["asof"], len(lat["lookup"]), "tickers;", tr["status"], tr["trading_days"], "days")
