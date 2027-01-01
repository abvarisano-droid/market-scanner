"""End-to-end scan: universe -> data -> signals -> valuation -> news/AI -> picks -> report."""
from __future__ import annotations

import json
import logging
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .labels import round_price
from . import charts, data, news_ai, signals, technical, tracker, universe, valuation, watchdog

log = logging.getLogger(__name__)
ROOT = Path(__file__).resolve().parent.parent
LATEST = ROOT / "data" / "latest_scan.json"
AI_USAGE = "data/ai_usage.json"  # relative to ROOT: per-run AI token and cost log the Brain reads (no key values)
MIN_COVERAGE = 0.4  # share of value and quality metrics a stock needs before its Mispricing score is ranked
TOP_N = 12  # Mispricing picks on the high side; half as many on the low side
# A scan is marked incomplete when more than this share of the tickers it asked prices for came back with none.
# Past scans (data/health_log.csv, 29 scans from 2026-10-30 to 2026-12-28): 0.2% to 1.3% of the universe had no price
# data, the slow rise being names that left their index since the Russell list was saved. 5% is about four times the
# worst of them, so ordinary delistings stay well under it, while a throttled night that loses one batch of 250 of
# about 2,600 tickers (9.6%) is caught. It matches health.MIN_PRICE_SHARE (warn below 95% with prices).
MAX_REFUSED_SHARE = 0.05


_RUN_ID = os.getenv("GITHUB_RUN_ID") or uuid.uuid4().hex[:12]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive_index(idx) -> pd.DatetimeIndex:
    idx = pd.DatetimeIndex(idx)
    return idx.tz_localize(None) if idx.tz is not None else idx


FRESH_TRIES = 4      # SPY downloads before giving up on the closed session's bar
FRESH_WAIT = 5 * 60  # seconds between them: about 15 minutes in all, which the 60 minute limit of the scan job allows for
_sleep = time.sleep  # module-level hook so tests never really sleep


class StaleSession(RuntimeError):
    """The price source has no benchmark bar for the session this run must label. Nothing is published."""


class BenchmarkRefused(RuntimeError):
    """The price source sent no benchmark prices at all, so the session cannot be checked. Not a stale session (the bar
    may well exist) and not an incomplete scan (nothing can be graded without SPY). Nothing is published."""


def _session(now: datetime | None = None) -> pd.Timestamp:
    """The session this run labels: SCAN_SESSION (the date the gate asked for) or else the newest closed New York session."""
    closed = pd.Timestamp(watchdog.market_date(now or _now()))
    asked = os.getenv("SCAN_SESSION")
    if not asked:
        return closed
    want = pd.Timestamp(asked).normalize()
    if want > closed:
        raise StaleSession(f"SCAN_SESSION {want.date()} has not closed yet (newest closed session {closed.date()}); "
                           "nothing published")
    return want


def _bench_dates(price_map: dict[str, pd.DataFrame]) -> pd.DatetimeIndex:
    df = price_map.get(universe.BENCHMARK)
    if df is None or not len(df):
        return pd.DatetimeIndex([])
    return _naive_index(df["Close"].dropna().index).normalize()


def _stale(price_map: dict[str, pd.DataFrame], session: pd.Timestamp) -> StaleSession:
    dates = _bench_dates(price_map)
    have = dates[dates <= session]
    last = have[-1].date() if len(have) else "none"
    return StaleSession(f"{universe.BENCHMARK} has no bar for {session.date()} (its last bar on or before it is {last}). "
                        f"Stopped after {FRESH_TRIES} tries; nothing published, so the day before is not published again.")


def _wait_for_session(session: pd.Timestamp) -> dict[str, pd.DataFrame]:
    """Ask for SPY alone until it has the session's bar: up to FRESH_TRIES times, FRESH_WAIT apart, then StaleSession,
    or BenchmarkRefused when no try sent SPY at all. Returns that download, 2 years like the scan's own, so a SPY that
    the big download refuses (its batch failed) is taken from here: that night is incomplete, never stale."""
    seen = False
    for attempt in range(1, FRESH_TRIES + 1):
        got = data.prices([universe.BENCHMARK], period="2y")
        if session in _bench_dates(got):
            return got
        seen = seen or len(_bench_dates(got)) > 0
        if attempt < FRESH_TRIES:
            log.warning("%s has no bar for %s yet (try %d of %d); waiting %ds",
                        universe.BENCHMARK, session.date(), attempt, FRESH_TRIES, FRESH_WAIT)
            _sleep(FRESH_WAIT)
    if not seen:
        raise BenchmarkRefused(f"the price source sent no {universe.BENCHMARK} prices in {FRESH_TRIES} tries, so the "
                               f"{session.date()} session could not be checked; nothing published")
    raise _stale(got, session)


def _asof(price_map: dict[str, pd.DataFrame], now: datetime | None = None,
          session: pd.Timestamp | None = None) -> pd.Timestamp:
    """The scan's US market date: the closed New York session (or SCAN_SESSION), and only when SPY has a bar for it.

    The run time never sets the date. A cron that starts hours late (after midnight UTC, when Asian markets
    already show a partial next-day bar) or a hand-run during market hours still gets the session that closed.
    Every series is then cut at this date (_cut), so no call is scored on a bar after it and the next-close
    entry rule can never use a close that was known when the call was made.
    Dec 2026: this took the earlier of SPY's last bar and the closed session, so a run Yahoo had not caught up with
    published the day before again (pull requests 98, 99, 103, 108), and a partial bar for the open session hid a
    missing closed one (pull request 101). A missing bar now raises StaleSession instead."""
    session = _session(now) if session is None else session
    if session not in _bench_dates(price_map):
        raise _stale(price_map, session)
    return session


def _cut(price_map: dict[str, pd.DataFrame], asof: pd.Timestamp) -> dict[str, pd.DataFrame]:
    out = {}
    for t, df in price_map.items():
        keep = df[_naive_index(df.index).normalize() <= asof]
        if len(keep):
            out[t] = keep
    return out


def build_table(price_map: dict[str, pd.DataFrame], fundamentals: pd.DataFrame, uni: dict[str, str],
                tags: dict[str, list[str]] | None = None) -> pd.DataFrame:
    rows = []
    for t, df in price_map.items():
        try:
            tech = signals.technicals(df)
            tech["flags"] = signals.flags(tech)
        except Exception as exc:  # one bad ticker must not kill the scan
            log.warning("skipping %s: signals failed (%s)", t, exc)
            continue
        rows.append({"ticker": t, "index": uni.get(t), "indexes": (tags or {}).get(t) or [uni.get(t)], **tech})
    table = pd.DataFrame(rows).set_index("ticker")
    table = table.join(fundamentals, how="left")
    scored = valuation.score(table)
    dates = fundamentals.attrs.get("fund_dates", {})
    scored["fund_date"] = [dates.get(t) for t in scored.index]
    return scored


def index_snapshot(price_map: dict[str, pd.DataFrame]) -> list[dict]:
    out = []
    for name, sym in universe.INDEXES.items():
        df = price_map.get(sym)
        if df is None:
            continue
        try:
            t = signals.technicals(df)
        except Exception as exc:
            log.warning("index %s skipped (%s)", name, exc)
            continue
        out.append({"name": name, "symbol": sym, "level": t["price"], "chg_1d": t["chg_1d"],
                    "chg_1m": t["chg_1m"], "chg_3m": t["chg_3m"], "rsi": t["rsi"],
                    "pct_from_high": t["pct_from_high"]})
    return out


def run(indexes: list[str] | None = None, top_n: int = TOP_N, live_constituents: bool = True,
        max_tickers: int | None = None) -> dict:
    session = _session()
    spy = _wait_for_session(session)  # before the big download: a stale run stops here and publishes nothing
    tags = universe.universe_tags(indexes, live=live_constituents)
    uni = {t: v[0] for t, v in tags.items()}
    tickers = list(uni)[:max_tickers] if max_tickers else list(uni)
    log.info("scanning %d stocks", len(tickers))

    asked = tickers + list(universe.INDEXES.values()) + [universe.BENCHMARK]
    price_map = data.prices(asked, period="2y")
    if universe.BENCHMARK not in price_map:  # refused in its batch, but the SPY check has the bar: not a stale session
        price_map[universe.BENCHMARK] = spy[universe.BENCHMARK]
    bad_values = dict(getattr(price_map, "bad_values", {}))  # {ticker: dates of rejected closes}
    cleaned = dict(getattr(price_map, "cleaned", {}))  # those tickers without the rejected days, for grading only
    arrived = set(price_map)
    price_fetch = {**getattr(price_map, "fetch", {}), **price_counts(asked, arrived)}
    asof = _asof(price_map, session=session)
    marked = incomplete(price_fetch, asof.date().isoformat())  # None on a normal night
    price_map = _cut(price_map, asof)
    stock_prices = {t: price_map[t] for t in tickers if t in price_map}

    # technical rules (short-term and swing) on the same price data, SPY as the market reference.
    # The history, freshness and liquidity checks run first so illiquid names never cost a fundamentals call.
    bench_df = price_map[universe.BENCHMARK]
    bench = bench_df["Close"].dropna()
    tech = technical.scan_technical({t: technical.from_ohlcv(df) for t, df in stock_prices.items()},
                                    technical.from_ohlcv(bench_df))
    tech["dropped"]["no data"] += len(tickers) - len(stock_prices)
    passed = set(tech["spark"])

    checked = {t: df for t, df in stock_prices.items() if t in passed}
    try:
        fund = data.fundamentals(list(checked))
    except Exception as exc:
        log.warning("fundamentals failed (%s); scoring on prices only", exc)
        fund = pd.DataFrame(index=list(checked), columns=data.FUNDAMENTAL_FIELDS)
    fetch = dict(fund.attrs.get("fetch") or {"requested": len(checked), "ok": 0, "recovered": 0, "failed": len(checked)})
    table = build_table(checked, fund, uni, tags)

    # rank the most mispriced in both directions, only where we have real data
    eligible = table[(table["coverage"] >= MIN_COVERAGE) & table.index.isin(passed)]
    cands = pd.concat([eligible.nlargest(top_n, "mispricing"), eligible.nsmallest(top_n // 2, "mispricing")])
    cands = cands[~cands.index.duplicated()]  # a small field puts a name in both lists: analyze and log it once

    picks = []
    news_ai.start_run()
    for t, r in cands.iterrows():
        row = {"ticker": t, **r.to_dict()}
        try:
            res = news_ai.analyze(row, data.news(t))
        except Exception as exc:
            log.warning("news/AI step failed for %s (%s); using rules", t, exc)
            res = {**news_ai.rule_based_call(row, 0.0), "sentiment": 0.0, "headlines": []}
        picks.append({**_clean(row), **res, "lens": "mispricing"})

    tech_calls = []
    for hz, h in tech["horizons"].items():
        for r in h["top_bull"] + h["top_bear"]:
            if r["label"] in ("Bullish", "Bearish"):
                tech_calls.append({"ticker": r["ticker"], "index": uni.get(r["ticker"]), "call": r["label"],
                                   "price": _finite(table.loc[r["ticker"], "price"]) if r["ticker"] in table.index else None,
                                   "score": r["score"], "thesis": "; ".join(r["reasons"]), "source": "technical",
                                   "lens": hz})

    try:
        bench_n = tracker._naive(bench)
        bench_at = float(bench_n[bench_n.index <= asof].iloc[-1])  # benchmark close on or before the as-of date
        prior = tracker.load()
        other = prior[(prior["date"] == asof) & (prior["run_id"].astype(str) != str(_RUN_ID))] if not prior.empty else prior
        # Before logging: the open calls' prices can still change the mark, and an incomplete scan logs no new call.
        hist = {t: df["Close"] for t, df in price_map.items()}
        hist.update({t: d["Close"] for t, d in _cut(cleaned, asof).items() if t not in hist})  # a bad close is one missing day
        missing = [t for t in prior["ticker"].unique() if t not in hist]
        if missing:
            late = data.prices(missing)
            bad_values.update(getattr(late, "bad_values", {}))
            hist.update({t: d["Close"] for t, d in _cut(late, asof).items()})
            hist.update({t: d["Close"] for t, d in _cut(getattr(late, "cleaned", {}), asof).items() if t not in hist})
            # a ticker that arrives now was not refused; failed_batches and skipped stay those of the main download
            price_fetch.update(price_counts(asked + missing, arrived | set(late)))
            marked = incomplete(price_fetch, asof.date().isoformat())
        if len(other):  # idempotent: a late, backup or catch-up run never adds to a date another run already logged
            log.info("as-of %s is already logged by an earlier run (%d rows): not logging again", asof.date(), len(other))
            led = prior
        else:  # on an incomplete scan the next complete one logs what still qualifies, with its own date and price
            led = tracker.log_picks([] if marked else picks + tech_calls, bench_at, today=asof, run_id=_RUN_ID)
            ours = led[(led["date"] == asof) & (led["run_id"].map(tracker._rid) == tracker._rid(_RUN_ID))]
            try:  # only this run's own calls: never stamp an older call with tonight
                tracker.record_published(ours, _now())
            except Exception as exc:  # derived data: the call log and the grades never depend on it
                log.warning("publishing times not recorded (%s)", exc)
        asof_day = asof.date().isoformat()
        bad_values = {t: [d for d in v if d <= asof_day] for t, v in bad_values.items()}
        ev = tracker.evaluate(led, hist, bench, _last_grades(), incomplete=bool(marked), bad_values=bad_values)
        try:
            ev = tracker.mark_published_late(ev, tracker.load_published())
        except Exception as exc:
            log.warning("published_late marks skipped (%s)", exc)
        scorecard = tracker.scorecard(tracker.corrected(ev), tracker.trading_days(led, bench))
        ledger_rows = _clean_records(ev)
    except Exception as exc:  # the track record must not take the scan down; the ledger file is already safe
        log.exception("tracker stage failed (%s); scan continues without a scorecard", exc)
        scorecard = {"total_picks": 0, "trading_days": 0, "status": "still noise",
                     "note": "Track record unavailable for this run."}
        ledger_rows = []

    if marked:  # a forced rerun whose prices were refused: a complete scan of the same date stays as it is
        try:
            last = json.loads(LATEST.read_text())
        except (OSError, ValueError):
            last = {}
        if last.get("date") == asof.date().isoformat() and not last.get("incomplete"):
            raise RuntimeError(f"a complete scan of {last['date']} is already in: this incomplete run publishes nothing")

    try:  # 3 year candles for every called ticker: one extra batched download of about 70 names
        called = sorted(set(led["ticker"])) if ledger_rows else []
        cur = {t: table.loc[t, "currency"] for t in called if t in table.index and "currency" in table}
        got = charts.collect(called, currencies={k: v for k, v in cur.items() if isinstance(v, str)},
                             until=asof.date().isoformat()) if called else {}
        if got:  # an empty download keeps the previous file instead of wiping every chart
            store = ROOT / "data" / "charts.json"
            # A called stock that did not arrive keeps its last chart, which carries its own date. Every night, not only
            # an incomplete one: that rule does not count this download, and tests/test_charts.py fails on lost files.
            got = {t: c for t, c in charts.load(store).items() if t in called} | got
            charts.save(got, store)
    except Exception as exc:  # charts are optional; the scan and ledger never depend on them
        log.warning("charts step failed (%s); keeping the previous data/charts.json", exc)

    try:
        news_ai.save_usage(ROOT / AI_USAGE, asof.date().isoformat(), _RUN_ID)
    except Exception as exc:  # cost logging is optional and must never fail the scan
        log.warning("AI usage log not written (%s)", exc)
    funnel = _funnel(tags, tickers, stock_prices, tech, len(eligible), len(picks))
    listed = indexes or universe.DEFAULT_INDEXES
    # a --max test run cuts the universe on purpose: only judge baskets that still have stocks in it
    judged = [n for n in listed if not max_tickers or n in universe.DROPPED or funnel["by_index_stages"]["universe"].get(n)]
    dropped = dropped_baskets(judged, universe.DROPPED, funnel["by_index_stages"])
    funnel["baskets"] = {"listed": len(listed), "scanned": funnel_scanned(funnel),
                         "index_levels": len(universe.INDEXES)}
    result = {
        "date": asof.date().isoformat(),
        "incomplete": marked,
        "dropped_baskets": dropped,
        # index lists that came from a backup (cached or built-in) list instead of their live source this run
        "universe_fallbacks": universe_fallbacks(listed),
        "funnel": funnel,
        # read by scanner/health.py: how many Yahoo fundamentals calls worked, and how many tickers' prices came back
        "fetch": {"fundamentals": fetch, "prices": price_fetch},
        "spy_spark": [round_price(x) for x in bench.tail(60)],
        "technical": {k: tech[k] for k in ("asof", "dropped", "horizons", "scores", "spark")},
        "indexes": index_snapshot(price_map),
        "picks": picks,
        "movers": _movers(table),
        "sectors": signals.sector_rotation(table).reset_index().to_dict("records"),
        "table": _clean_records(table.reset_index()),
        "scorecard": scorecard,
        "ledger": ledger_rows,
    }
    if not ledger_rows and (last := _last_grades()) is not None and len(last):
        result["last_ledger"] = _clean_records(last)  # a failed stage must not lose the last known closes
    LATEST.parent.mkdir(parents=True, exist_ok=True)
    LATEST.write_text(json.dumps(result, default=str))
    try:
        write_report(result)
    except Exception as exc:
        log.exception("report failed (%s); latest_scan.json is saved", exc)
    return result


def price_counts(asked: list[str], arrived: set[str]) -> dict:
    """{requested, delivered, refused}: how many different tickers were asked for, came back and did not."""
    want = set(asked)
    got = len(want & arrived)
    return {"requested": len(want), "delivered": got, "refused": len(want) - got}


def incomplete(price_fetch: dict | None, day: str) -> dict | None:
    """{requested, refused, share, max_share, note} when the price source refused more than MAX_REFUSED_SHARE of the
    tickers asked for, else None. `note` is what the watchdog report and the site show."""
    asked, refused = (price_fetch or {}).get("requested") or 0, (price_fetch or {}).get("refused") or 0
    if not asked or refused / asked <= MAX_REFUSED_SHARE:
        return None
    return {"requested": asked, "refused": refused, "share": round(refused / asked, 3), "max_share": MAX_REFUSED_SHARE,
            "note": incomplete_note(day, refused, asked)}


def incomplete_note(day: str, refused: int, asked: int) -> str:
    return (f"The {day} scan is incomplete: no usable prices came back for {refused:,} of {asked:,} "
            f"ticker{'' if asked == 1 else 's'}. A call whose stock still has no price keeps its earlier grades and "
            "gets no new one until a later scan. No new calls were logged because this scan was incomplete.")


def dropped_baskets(names, load_failures: dict[str, str], stages: dict) -> list[dict]:
    """Every basket with no stock that passed the data checks, with the reason, so the site flag fires whenever
    a basket is effectively missing: its list failed to load, its prices did not download (for example the download
    budget ran out before its batches), or none of its stocks passed the checks."""
    out = []
    for n in names:
        if n in load_failures:
            out.append({"name": n, "reason": load_failures[n]})
        elif not stages["universe"].get(n):
            out.append({"name": n, "reason": "no constituents listed"})
        elif not stages["with_data"].get(n):
            out.append({"name": n, "reason": f"no price data for any of its {stages['universe'][n]} stocks"})
        elif not stages["passed_checks"].get(n):
            out.append({"name": n, "reason": "no stock passed the data checks"})
    return out


def universe_fallbacks(names) -> list[dict]:
    """[{name, source, count, asof, reason, ...}] for each listed index whose list did not come from its live source."""
    return [{"name": n, **universe.FALLBACKS[n]} for n in names if n in universe.FALLBACKS]


def funnel_scanned(funnel: dict) -> int:
    return sum(1 for v in funnel["by_index_stages"]["passed_checks"].values() if v)


def _funnel(tags, tickers, stock_prices, tech, n_scored, n_picks) -> dict:
    base = {"universe": len(tickers), "with_data": len(stock_prices), "passed_checks": tech["passed_checks"]}
    # per index: a stock in two indexes counts once in each, so these can sum to more than the universe
    stages: dict[str, dict] = {"universe": {}, "with_data": {}, "passed_checks": {}}
    passed = set(tech["spark"])
    for t in tickers:
        for ix in tags.get(t) or [None]:
            stages["universe"][ix] = stages["universe"].get(ix, 0) + 1
            if t in stock_prices:
                stages["with_data"][ix] = stages["with_data"].get(ix, 0) + 1
            if t in passed:
                stages["passed_checks"][ix] = stages["passed_checks"].get(ix, 0) + 1
    f = {"mispricing": {**base, "scored": n_scored, "picks": n_picks},
         "by_index": stages["universe"], "by_index_stages": stages, "dropped": tech["dropped"]}
    for hz, h in tech["horizons"].items():
        f[hz] = {**base, "scored": h["scored"], "picks": len(h["top_bull"]) + len(h["top_bear"])}
    return f


def _movers(table: pd.DataFrame) -> list[dict]:
    flagged = table[table["flags"].map(len) > 0].copy()
    flagged["abs"] = flagged["chg_1d"].abs()
    cols = ["index", "shortName", "price", "chg_1d", "vol_ratio", "flags"]
    return _clean_records(flagged.nlargest(25, "abs")[cols].reset_index())


def _clean(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, (float, np.floating)) and not np.isfinite(v):
            v = None
        elif isinstance(v, np.generic):
            v = v.item()
        out[k] = v
    return out


def _last_grades() -> pd.DataFrame | None:
    """The graded ledger of the last scan (of the last good one after a failed tracker stage), or None: the only trace of a stock the price source has since dropped."""
    try:
        scan = json.loads(LATEST.read_text())
        last = pd.DataFrame(scan["ledger"] or scan.get("last_ledger"))
        last.attrs["date"] = scan.get("date")  # so a second run for one date is not counted as another night
        return last
    except (OSError, ValueError, KeyError):
        return None


def _clean_records(df: pd.DataFrame) -> list[dict]:
    return [_clean(r) for r in df.to_dict("records")]


def _finite(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if np.isfinite(x) else None


def _num(x, fmt: str) -> str:
    return "n/a" if _finite(x) is None else format(float(x), fmt)


def _pct(x):
    return "n/a" if _finite(x) is None else f"{x:+.1%}"


def write_report(res: dict) -> Path:
    L = [f"# Market Scan, {res['date']}", ""]
    for fb in res.get("universe_fallbacks") or []:
        what = (f"the cached list from {fb.get('asof') or 'an unknown date'}" if fb.get("source") == "cache"
                else "a built-in backup basket, not the full index")
        L.append(f"> **Universe warning:** {fb['name']} used {what} ({fb.get('count')} names). {fb.get('reason', '')}")
    if res.get("universe_fallbacks"):
        L.append("")
    L += ["## Global indexes", "",
         "| Index | Level | 1D | 1M | 3M | From 52w high |", "|---|---|---|---|---|---|"]
    for i in res["indexes"]:
        L.append(f"| {i['name']} | {_num(i['level'], ',.0f')} | {_pct(i['chg_1d'])} | {_pct(i['chg_1m'])} | "
                 f"{_pct(i['chg_3m'])} | {_pct(i['pct_from_high'])} |")
    L += ["", "## Top calls", ""]
    inc = res.get("incomplete")  # nothing was logged: say so instead of listing rankings as calls
    if inc:
        L += [inc["note"], ""]
    for p in sorted([] if inc else res["picks"], key=lambda p: -(p.get("mispricing") or 0)):
        L += [f"### {p['ticker']} ({p.get('shortName') or ''}): **{p['call']}** "
              f"(confidence {p.get('confidence')}, mispricing {_num(p.get('mispricing'), '+.0f')})",
              f"*{p.get('index')}, {p.get('sector') or 'n/a'}, price {_num(p.get('price'), ',.2f')}*", "",
              p.get("thesis", "")]
        if p.get("catalysts"):
            L.append(f"\n**Catalysts:** {p['catalysts']}  \n**Risks:** {p.get('risks', '')}")
        for h in (p.get("headlines") or [])[:3]:
            L.append(f"- [{h['title']}]({h['link']})")
        L.append("")
    for hz, title in () if inc else (("short_term", "Short-term"), ("swing", "Swing")):
        h = res["technical"]["horizons"][hz]
        L += [f"## {title} technical signals", ""]
        for side, rows in (("Bullish", h["top_bull"][:5]), ("Bearish", h["top_bear"][:5])):
            for r in rows:
                L.append(f"- **{r['ticker']}** {side} ({_num(r['score'], '.0f')}): {'; '.join(r['reasons'])}")
        L.append("")
    L += ["## Unusual movers", ""]
    for m in res["movers"][:15]:
        L.append(f"- **{m['ticker']}** {_pct(m['chg_1d'])}: {', '.join(m['flags'])}")
    sc = res["scorecard"]
    L += ["", "## Track record", "", "Not investment advice. Calls are graded from the first close after the signal on a day when both the stock and the S&P 500 closed.", "", "```", json.dumps(sc, indent=2), "```", ""]
    out = ROOT / "reports" / f"{res['date']}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L))
    (ROOT / "reports" / "latest.md").write_text("\n".join(L))
    return out
