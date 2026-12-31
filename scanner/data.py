"""Market data fetching (Yahoo Finance via yfinance) with a simple disk cache."""
from __future__ import annotations

import json
import logging
import threading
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


def _split(raw: pd.DataFrame, chunk: list[str], bad_values: dict[str, list[str]],
           cleaned: dict[str, pd.DataFrame] | None = None) -> dict[str, pd.DataFrame]:
    """{ticker: frame} for the scan. A ticker with a bad close (zero, negative, infinite, not a number) stays out of
    the scan as before; its bad dates go to `bad_values` and its other days to `cleaned`, so grading loses only those
    days (scanner/tracker.py). A series of 30 bars or fewer is too short to scan and also goes to `cleaned`: grading
    uses it when it holds a whole window."""
    out = {}
    multi = isinstance(raw.columns, pd.MultiIndex)
    if not multi and len(chunk) != 1:
        return {}  # No ticker labels to tell us whose prices these are.
    for t in chunk:
        try:
            df = raw[t] if multi else raw
            df = df.dropna(subset=["Close"])
        except KeyError:
            continue
        close = df["Close"]
        if len(close) and not (pd.api.types.is_numeric_dtype(close)
                               and (close > 0).all() and (close < float("inf")).all()):
            num = pd.to_numeric(close, errors="coerce")
            ok = (num > 0) & (num < float("inf"))
            bad_values[t] = sorted({str(d)[:10] for d in close.index[~ok]})
            good = df[ok].assign(Close=num[ok])
            if cleaned is not None and len(good):
                cleaned[t] = good
        elif len(df) > 30:
            out[t] = df
        elif cleaned is not None and len(df):  # too short to scan, but it may hold a whole grading window
            cleaned[t] = df
    return out


class PriceMap(dict):
    """{ticker: OHLCV frame}, plus `fetch`: how many tickers were asked for, delivered and refused."""
    fetch: dict = {}

    def __init__(self):
        super().__init__()
        self.bad_values: dict[str, list[str]] = {}  # {ticker: dates of rejected closes}: no evidence that trading stopped
        self.cleaned: dict[str, pd.DataFrame] = {}  # those tickers without the rejected days, for grading only


def prices(tickers: list[str], period: str = "1y", chunk_size: int = CHUNK,
           budget: float = DOWNLOAD_BUDGET) -> PriceMap:
    """Daily OHLCV per ticker, downloaded in batches with threads, a per-call timeout and one retry.

    A failed batch is logged and skipped (those tickers count as "no data"), and no new batch starts
    once the total time budget is spent, so a slow Yahoo day cannot hang the nightly job.

    The result carries .fetch = {requested, delivered, refused, failed_batches, skipped}: refused is every requested
    ticker with no usable series (an empty or short answer, a batch that failed twice, or one skipped after the
    budget, which is also counted in skipped). A night when Yahoo refuses most calls then shows in the scan's data.
    """
    import yfinance as yf

    tickers = list(dict.fromkeys(tickers))
    out = PriceMap()
    failed = skipped = 0
    start = time.monotonic()
    for i in range(0, len(tickers), chunk_size):
        chunk = tickers[i:i + chunk_size]
        if time.monotonic() - start > budget:
            skipped = len(tickers) - i
            log.warning("download budget spent, skipping %d tickers", skipped)
            break
        for attempt in (1, 2):
            try:
                raw = yf.download(chunk, period=period, interval="1d", group_by="ticker", auto_adjust=True,
                                  progress=False, threads=True, timeout=DOWNLOAD_TIMEOUT)
                out.update(_split(raw, chunk, out.bad_values, out.cleaned))
                break
            except Exception as exc:
                log.warning("batch %d-%d attempt %d failed: %s", i, i + len(chunk), attempt, exc)
        else:
            failed += 1
    out.fetch = {"requested": len(tickers), "delivered": len(out), "refused": len(tickers) - len(out),
                 "failed_batches": failed, "skipped": skipped}
    return out


# Dec 2026: the nightly first pass fired ~2,350 calls from 16 threads in about 20 seconds. After ~540 of them Yahoo
# rate-limits the crumb endpoint (HTTP 429) for many minutes; every later call fails at once with a 401, and retry
# rounds 5 and 15 seconds later recovered 0 (reproduced locally 2026-12-08: 541 of 1,989). So calls are now paced
# across all threads, rows are cached across nights, and retry rounds wait long enough for the throttle to lift.
# (pause in seconds, workers). Few workers: a shared Yahoo crumb 401s when many threads mint it at once.
INFO_RETRY_ROUNDS = ((90, 2), (180, 2))
FUNDAMENTALS_RETRY_BUDGET = 20 * 60  # seconds. Leaves the 45 minute scan job room for prices and tests.
CALL_INTERVAL = 0.25   # seconds between Yahoo call starts across all threads (about 4 a second)
FRESH_HOURS = 72       # a cached row this young is used without asking Yahoo (fundamentals move quarterly)
STALE_DAYS = 14        # an older cached row stands in when Yahoo will not answer; counted as "stale"


def _cache_file(ticker: str) -> Path:
    return CACHE / f"info_{ticker}.json"


def _cached(ticker: str, max_age: float) -> dict | None:
    """The cached non-empty row for a ticker if it is at most `max_age` seconds old, else None.

    The fetch time is stored in the row ("_fetched", epoch seconds) because a CI cache restore need not keep file
    times; rows written before that field existed fall back to the file's mtime."""
    f = _cache_file(ticker)
    if not f.exists():
        return None
    try:
        raw = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    fetched = raw.get("_fetched") or f.stat().st_mtime
    row = {k: raw.get(k) for k in FUNDAMENTAL_FIELDS}
    if time.time() - fetched > max_age or _empty(row):
        return None
    # File time is only a cache expiry fallback, never evidence of a fetch date.
    return {**row, "_fetched": raw.get("_fetched")}


def _store(ticker: str, row: dict) -> dict:
    stamped = {**row, "_fetched": time.time()}
    _cache_file(ticker).write_text(json.dumps(stamped), encoding="utf-8")
    return stamped


_pace_lock = threading.Lock()
_next_call = 0.0
_pace_clock = time.monotonic  # real clock on purpose: tests fake _clock for the budget, not for pacing
_pace_sleep = time.sleep


def _pace(interval: float) -> None:
    """Block until this thread's slot: call starts are at least `interval` seconds apart across all threads."""
    global _next_call
    if interval <= 0:
        return
    with _pace_lock:
        now = _pace_clock()
        slot = max(now, _next_call)
        _next_call = slot + interval
    if slot > now:
        _pace_sleep(slot - now)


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


CRUMB_BACKOFF_BASE = 2    # seconds before the retry after a crumb refresh; doubles for each refresh that did not help
CRUMB_BACKOFF_CAP = 30    # seconds, ceiling for that backoff
_sleep = time.sleep       # module-level hook so tests never really sleep
_clock = time.monotonic   # module-level hook so tests can fake the budget clock

_crumb_lock = threading.Lock()
_crumb_gen = 0        # bumped by each refresh; a thread refreshes only if it saw the current one
_crumb_streak = 0     # refreshes in a row that were not followed by a non-empty answer
_crumb_refreshes = 0  # refreshes since the process started (fundamentals() reports the difference)
_local = threading.local()  # per thread: hit (a 401 was logged) and deadline (the calling fundamentals() call's)


class _CrumbLogHandler(logging.Handler):
    """Flags the calling thread when yfinance logs a 401 / Invalid Crumb error (it hides the exception by default)."""

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = record.getMessage()
        except Exception:
            return
        if record.levelno >= logging.ERROR and ("401" in msg or "Invalid Crumb" in msg):
            _local.hit = True


def _ensure_crumb_handler() -> None:
    """Attach one _CrumbLogHandler to the 'yfinance' logger (idempotent). The logger's level is left alone."""
    yf_log = logging.getLogger("yfinance")
    with _crumb_lock:
        if not any(isinstance(h, _CrumbLogHandler) for h in yf_log.handlers):
            yf_log.addHandler(_CrumbLogHandler())


def _is_401(exc: BaseException) -> bool:
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return status == 401 or "Invalid Crumb" in str(exc)


def _crumb_generation() -> int:
    return _crumb_gen


def _refresh_crumb(seen_gen: int) -> bool:
    """Single flight: drop the crumb only if nobody has since the caller recorded `seen_gen`, then back off.

    With many threads, one wave of 401s costs one refresh. Every caller still sleeps before its retry, unless
    that sleep would pass the fundamentals deadline: then it returns False (no sleep, no retry)."""
    global _crumb_gen, _crumb_streak, _crumb_refreshes
    with _crumb_lock:
        if _crumb_gen == seen_gen:
            _crumb_gen += 1
            _crumb_refreshes += 1
            _crumb_streak += 1
            _drop_yahoo_crumb()
            log.warning("yahoo crumb 401: refreshed the crumb (generation %d)", _crumb_gen)
        delay = min(CRUMB_BACKOFF_BASE * 2 ** max(_crumb_streak - 1, 0), CRUMB_BACKOFF_CAP)
    deadline = getattr(_local, "deadline", None)  # set by the fundamentals() call this thread works for
    if deadline is not None and _clock() + delay > deadline:
        return False
    _sleep(delay)
    return True


def _ask(ticker: str) -> tuple[dict, bool]:
    """One yfinance call. Returns (row, hit) where hit says this call met a crumb 401, raised or only logged."""
    import yfinance as yf

    _ensure_crumb_handler()
    _pace(getattr(_local, "interval", 0) or 0)  # set by fundamentals(); direct callers are not paced
    _local.hit = False
    hit = False
    try:
        info = yf.Ticker(ticker).info or {}
    except Exception as exc:
        log.debug("info %s failed: %s", ticker, exc)
        info, hit = {}, _is_401(exc)
    hit = hit or bool(getattr(_local, "hit", False))
    _local.hit = False
    return {k: info.get(k) for k in FUNDAMENTAL_FIELDS}, hit


def _info(ticker: str) -> dict:
    """Yahoo fundamentals for one ticker. An empty answer is returned but never cached, so a retry or a re-run asks
    again. If an empty answer came with a 401 Invalid Crumb (raised, or logged by yfinance), the crumb is refreshed
    once per wave of 401s, the call backs off, and the ticker is asked exactly one more time."""
    global _crumb_streak
    CACHE.mkdir(parents=True, exist_ok=True)
    row = _cached(ticker, FRESH_HOURS * 3600)
    if row is not None:
        return row
    seen = _crumb_generation()
    row, hit = _ask(ticker)
    if hit and _empty(row):
        if _refresh_crumb(seen):
            row, _ = _ask(ticker)
    if not _empty(row):
        _crumb_streak = 0
        return _store(ticker, row)
    return row


def fundamentals(tickers: list[str], workers: int = 4, retry_rounds=INFO_RETRY_ROUNDS,
                 sleep=time.sleep, budget: float = FUNDAMENTALS_RETRY_BUDGET,
                 interval: float | None = None) -> pd.DataFrame:
    """Fundamentals for every ticker, then slower retry rounds for the ones that came back empty.

    Nov 2026: at ~2,300 calls a night Yahoo throttled most of them and 60% of stocks silently lost their
    fundamentals (and so their mispricing score). The result carries attrs["fetch"] = {requested, ok, recovered,
    failed, skipped, stale, crumb_refreshes} so the run's health record can show it. Calls start at most one per
    `interval` seconds (CALL_INTERVAL by default) across all workers. A ticker Yahoo still will not answer after the
    retries gets its last cached row if that is at most STALE_DAYS old; those count in "stale" (and in "ok").

    The crumb is dropped once at the start so no stale one from earlier in the process is reused (a 401 inside
    _info refreshes it again, see _info). Each retry round drops it too. The deadline is start + `budget` seconds.
    No new round starts after it, a started round stops asking tickers once it passes (those count in "skipped"),
    and a crumb backoff that would end past it is not slept. The first full pass is never cut. So a bad Yahoo
    day cannot eat the whole scan job."""
    started = _clock()
    deadline = started + budget  # local on purpose: overlapping calls (Streamlit sessions) must not share it
    pace = CALL_INTERVAL if interval is None else interval

    def info(t: str) -> dict:
        prev, prev_pace = getattr(_local, "deadline", None), getattr(_local, "interval", 0)
        _local.deadline = deadline  # lets _refresh_crumb see this call's deadline on this worker thread
        _local.interval = pace
        try:
            return _info(t)
        finally:
            _local.deadline, _local.interval = prev, prev_pace

    refreshes_before = _crumb_refreshes
    _drop_yahoo_crumb()
    with ThreadPoolExecutor(workers) as ex:
        rows = dict(zip(tickers, ex.map(info, tickers)))
    first_fail = [t for t in tickers if _empty(rows[t])]
    todo = first_fail
    skipped = 0
    for pause, n in retry_rounds:
        if not todo:
            break
        if _clock() - started > budget:
            log.warning("fundamentals: retry budget spent, %d of %d still empty", len(todo), len(tickers))
            break
        log.warning("fundamentals: %d of %d empty, retrying after %ds with %d workers", len(todo), len(tickers), pause, n)
        _drop_yahoo_crumb()
        sleep(pause)
        cut: list[str] = []

        def ask(t: str) -> dict:
            if _clock() > deadline:
                cut.append(t)  # list.append is atomic across threads
                return rows[t]
            return info(t)

        with ThreadPoolExecutor(n) as ex:
            rows.update(zip(todo, ex.map(ask, todo)))
        if cut:
            skipped += len(cut)
            log.warning("fundamentals: budget ran out mid-round, skipped %d of %d", len(cut), len(todo))
        todo = [t for t in todo if _empty(rows[t])]
    recovered = len(first_fail) - len(todo)
    stale = 0
    for t in todo:
        row = _cached(t, STALE_DAYS * 86400)
        if row is not None:
            rows[t], stale = row, stale + 1
    if stale:
        log.warning("fundamentals: %d tickers use a cached row over %dh old (Yahoo did not answer)", stale, FRESH_HOURS)
        todo = [t for t in todo if _empty(rows[t])]
    df = pd.DataFrame([rows[t] for t in tickers], index=tickers, columns=FUNDAMENTAL_FIELDS)
    df.attrs["fund_dates"] = {t: time.strftime("%Y-%m-%d", time.gmtime(r["_fetched"]))
                              for t, r in rows.items() if r.get("_fetched")}
    df.attrs["fetch"] = {"requested": len(tickers), "ok": len(tickers) - len(todo),
                         "recovered": recovered, "failed": len(todo), "skipped": skipped, "stale": stale,
                         "crumb_refreshes": _crumb_refreshes - refreshes_before}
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
