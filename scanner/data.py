"""Market data fetching (Yahoo Finance via yfinance) with a simple disk cache."""
from __future__ import annotations

import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)
CACHE = Path(__file__).resolve().parent.parent / "data" / "cache"

FUNDAMENTAL_FIELDS = [
    "shortName", "sector", "industry", "country", "currency", "marketCap",
    "trailingPE", "forwardPE", "priceToBook", "enterpriseToEbitda", "pegRatio",
    "freeCashflow", "profitMargins", "revenueGrowth", "earningsGrowth", "returnOnEquity",
    "debtToEquity", "targetMeanPrice", "recommendationMean", "numberOfAnalystOpinions",
    "currentPrice", "shortPercentOfFloat",
]


CHUNK = 250            # tickers per yf.download call
DOWNLOAD_TIMEOUT = 60  # seconds per call (passed to yfinance)
DOWNLOAD_BUDGET = 25 * 60  # stop starting new chunks after this many seconds in total


def _split(raw: pd.DataFrame, chunk: list[str]) -> dict[str, pd.DataFrame]:
    out = {}
    multi = isinstance(raw.columns, pd.MultiIndex)
    for t in chunk:
        try:
            df = raw[t] if multi else raw
            df = df.dropna(how="all")
        except KeyError:
            continue
        if len(df) > 30:
            out[t] = df
    return out


def prices(tickers: list[str], period: str = "1y", chunk_size: int = CHUNK,
           budget: float = DOWNLOAD_BUDGET) -> dict[str, pd.DataFrame]:
    """Daily OHLCV per ticker, downloaded in batches with threads, a per-call timeout and one retry.

    A failed batch is logged and skipped (those tickers count as "no data"), and no new batch starts
    once the total time budget is spent, so a slow Yahoo day cannot hang the nightly job.
    """
    import yfinance as yf

    out: dict[str, pd.DataFrame] = {}
    start = time.monotonic()
    for i in range(0, len(tickers), chunk_size):
        chunk = tickers[i:i + chunk_size]
        if time.monotonic() - start > budget:
            log.warning("download budget spent, skipping %d tickers", len(tickers) - i)
            break
        for attempt in (1, 2):
            try:
                raw = yf.download(chunk, period=period, interval="1d", group_by="ticker", auto_adjust=True,
                                  progress=False, threads=True, timeout=DOWNLOAD_TIMEOUT)
                out.update(_split(raw, chunk))
                break
            except Exception as exc:
                log.warning("batch %d-%d attempt %d failed: %s", i, i + len(chunk), attempt, exc)
    return out


# (pause in seconds, workers). One worker: a shared Yahoo crumb 401s when many threads mint it at once.
# 2026-12-04 scan (run 47428783281): 16 workers, then 4, then 2, all kept the same dead crumb. 1,681 of 2,346
# names stayed empty and recovered was 0.
INFO_RETRY_ROUNDS = ((5, 1), (15, 1))
FUNDAMENTALS_RETRY_BUDGET = 12 * 60  # seconds. Leaves the 45 minute scan job room for prices and tests.


def _empty(row: dict) -> bool:
    return all(row.get(k) is None for k in FUNDAMENTAL_FIELDS)


def _drop_yahoo_crumb() -> None:
    """Forget Yahoo's cached cookie and crumb so the next call mints a matched pair.

    yfinance keeps one session for the process. A 401 Invalid Crumb sticks on that session, and later
    calls reuse it. Clearing these two fields is the supported reset (they are set back to None on a
    strategy change inside YfData). Missing or renamed attributes are ignored.
    """
    try:
        import yfinance as yf
        session = yf.data.YfData()
    except Exception:
        return
    lock = getattr(session, "_cookie_lock", None)

    def clear() -> None:
        if hasattr(session, "_crumb"):
            session._crumb = None
        if hasattr(session, "_cookie"):
            session._cookie = None

    if lock is None:
        clear()
        return
    with lock:
        clear()


def _info(ticker: str) -> dict:
    """Yahoo fundamentals for one ticker. An empty answer (Yahoo throttling shows up as 401 "Invalid Crumb" and an
    empty dict) is returned but never cached, so a retry or a re-run asks again instead of reusing the failure."""
    import yfinance as yf

    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"info_{ticker}.json"
    if f.exists() and time.time() - f.stat().st_mtime < 20 * 3600:
        row = json.loads(f.read_text())
        if not _empty(row):
            return row
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception as exc:
        log.debug("info %s failed: %s", ticker, exc)
        info = {}
    row = {k: info.get(k) for k in FUNDAMENTAL_FIELDS}
    if not _empty(row):
        f.write_text(json.dumps(row))
    return row


def fundamentals(tickers: list[str], workers: int = 16, retry_rounds=INFO_RETRY_ROUNDS,
                 sleep=time.sleep, budget: float = FUNDAMENTALS_RETRY_BUDGET) -> pd.DataFrame:
    """Fundamentals for every ticker, then slower retry rounds for the ones that came back empty.

    Nov 2026: at ~2,300 calls a night Yahoo throttled most of them and 60% of stocks silently lost their
    fundamentals (and so their mispricing score). The result carries attrs["fetch"] = {requested, ok, recovered,
    failed} so the run's health record can show it.

    Each retry round drops the cached crumb first. The clock stops new rounds once `budget` seconds have
    passed, so a bad Yahoo day cannot eat the whole scan job."""
    started = time.monotonic()
    with ThreadPoolExecutor(workers) as ex:
        rows = dict(zip(tickers, ex.map(_info, tickers)))
    first_fail = [t for t in tickers if _empty(rows[t])]
    todo = first_fail
    for pause, n in retry_rounds:
        if not todo:
            break
        if time.monotonic() - started > budget:
            log.warning("fundamentals: retry budget spent, %d of %d still empty", len(todo), len(tickers))
            break
        log.warning("fundamentals: %d of %d empty, retrying after %ds with %d workers", len(todo), len(tickers), pause, n)
        _drop_yahoo_crumb()
        sleep(pause)
        with ThreadPoolExecutor(n) as ex:
            rows.update(zip(todo, ex.map(_info, todo)))
        todo = [t for t in todo if _empty(rows[t])]
    df = pd.DataFrame([rows[t] for t in tickers], index=tickers)
    df.attrs["fetch"] = {"requested": len(tickers), "ok": len(tickers) - len(todo),
                         "recovered": len(first_fail) - len(todo), "failed": len(todo)}
    if todo:
        log.warning("fundamentals: %d of %d still empty after retries", len(todo), len(tickers))
    return df


def news(ticker: str, limit: int = 8) -> list[dict]:
    """Recent headlines: [{title, publisher, link, time}]."""
    import yfinance as yf

    try:
        items = yf.Ticker(ticker).news or []
    except Exception:
        return []
    out = []
    for it in items[:limit]:
        c = it.get("content", it)  # yfinance changed shape over versions
        out.append({
            "title": c.get("title", ""),
            "summary": c.get("summary", "") or "",
            "publisher": (c.get("provider") or {}).get("displayName", c.get("publisher", "")),
            "link": ((c.get("canonicalUrl") or {}).get("url") or c.get("link", "")),
            "time": c.get("pubDate") or c.get("providerPublishTime"),
        })
    return out


def earnings_dates(ticker: str, timeout: float = 10) -> list:
    """Published upcoming earnings date(s) from the Yahoo Finance calendar (may be empty or change).

    yfinance's calendar call takes no timeout argument, so it runs in a worker thread and is
    abandoned (as a daemon thread) after `timeout` seconds (an empty list), so one slow ticker cannot stall the export."""
    import queue
    import threading

    import yfinance as yf

    q: queue.Queue = queue.Queue(maxsize=1)

    def work():
        try:
            q.put(("ok", yf.Ticker(ticker).calendar))
        except Exception as e:  # passed back to the caller below
            q.put(("err", e))

    # A daemon thread, so a call that truly hangs cannot hold the process open at exit.
    threading.Thread(target=work, daemon=True).start()
    try:
        kind, cal = q.get(timeout=timeout)
    except queue.Empty:
        log.warning("earnings calendar for %s timed out after %ss", ticker, timeout)
        return []
    if kind == "err":
        raise cal
    cal = cal or {}
    return list(cal.get("Earnings Date") or []) if isinstance(cal, dict) else []
