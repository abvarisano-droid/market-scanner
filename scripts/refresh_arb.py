"""Daily merger arb refresh: data/arb/deals.json + latest Yahoo prices -> site/data/arb.json.

    python scripts/refresh_arb.py

Prices: the last daily close (yfinance, unadjusted) for every target and for the acquirer of every stock deal.
A deal whose target (or stock-deal acquirer) has no recent close is skipped and listed under "skipped" with a GitHub
warning, since that usually means the deal closed. A price request that fails twice is listed there too, marked
download_failed with the reason and the last price date, and the page shows it. On any other failure (deal file
invalid, every price request failed,
a bad price, no deal priced at all) it prints the reason to stderr,
leaves the last good site/data/arb.json untouched and exits 1, so the workflow step fails and GitHub emails the owner.
The scan watchdog (scanner/watchdog.py) also flags site/data/arb.json when its prices fall behind.
Not investment advice.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scanner import arb  # noqa: E402

DEALS = ROOT / "data" / "arb" / "deals.json"
OUT = ROOT / "site" / "data" / "arb.json"
RETRY_PAUSE = 3.0  # seconds before the one retry of a failed price request
FETCH_TIMEOUT = 15  # seconds per web request, so no request hangs for long
FETCH_BUDGET = 240  # seconds: no new price request starts after this, so the step stays well under its 10 minutes
DISCLAIMER = ("Not investment advice. Spreads and the implied chance are mechanical arithmetic on public prices and filed "
              "terms, not forecasts or recommendations. Prices can be delayed or wrong.")


class RefreshError(Exception):
    pass


def tickers_needed(book: dict) -> list[str]:
    out = set()
    for d in book["deals"]:
        out.add(d["target_ticker"]["value"])
        if d["exchange_ratio"]["value"]:
            out.add(d["acquirer_ticker"]["value"])
    return sorted(out)


class Closes(dict):
    """{ticker: (date, close)}, plus `failed`: {ticker: kind of error} for a request that failed, which is not the same as
    Yahoo having no prices for it."""

    def __init__(self):
        super().__init__()
        self.failed: dict[str, str] = {}


def yahoo_closes(tickers: list[str]) -> Closes:
    """The last close from the last 10 trading days, cut at the newest closed US session (same rule as the scan), so a
    run during market hours never prices a deal off a partial intraday bar.

    One ticker at a time: threads opening yfinance's sqlite cache for the first time (every fresh runner) collide with
    "database is locked" (HZO, Dec 29), and a dozen tickers need no threads. A failed request is asked once more."""
    import yfinance as yf
    from yfinance.exceptions import YFPricesMissingError

    from scanner.watchdog import market_date

    asof = market_date(datetime.now(timezone.utc))
    out, pending, why = Closes(), list(tickers), {}
    deadline = time.monotonic() + FETCH_BUDGET
    for attempt in (1, 2):
        if attempt == 2 and pending:
            time.sleep(RETRY_PAUSE)
        again = []
        for t in pending:
            if time.monotonic() >= deadline:
                why.setdefault(t, "OutOfTime")
                continue
            try:
                s = yf.Ticker(t).history(period="10d", interval="1d", auto_adjust=False, timeout=FETCH_TIMEOUT,
                                         raise_errors=True)["Close"].dropna()
            except Exception as e:
                again.append(t)
                # the library's own words go to the run's log only; the page gets the kind of error
                print(f"Price request {attempt} for {t} failed: {' '.join(repr(e).split())[:500]}", file=sys.stderr)
                why[t] = None if isinstance(e, YFPricesMissingError) else type(e).__name__
                continue
            why.pop(t, None)
            s = s[[ts.date() <= asof for ts in s.index]]
            if len(s):
                out[t] = (s.index[-1].date().isoformat(), float(s.iloc[-1]))
        pending = again
    out.failed = {t: kind for t, kind in why.items() if kind}
    return out


def public_deal(d: dict) -> dict:
    """The deal as the page shows it: every fact keeps its source_url, as_of and verified flag."""
    keep = ("id", "status") + arb.TERM_FIELDS + ("steps", "proxy_url")
    return {k: d[k] for k in keep if k in d}


def last_price_dates(page: dict) -> dict[str, str | None]:
    """{deal id: date of the last close we priced it at}, from the page written last time. A page of another shape
    gives no dates; it never stops the run."""
    try:
        out = {s["id"]: s.get("last_price_date") for s in page.get("skipped", [])}
        out.update({d["id"]: d.get("calc", {}).get("price_date") for d in page.get("deals", [])})
    except (AttributeError, KeyError, TypeError):
        return {}
    return out


def build(book: dict, closes: dict[str, tuple[str, float]], today: date, now: datetime | None = None,
          prev: dict | None = None) -> dict:
    errs = arb.validate_book(book)
    if errs:
        raise RefreshError("deals.json is invalid: " + "; ".join(errs[:5]))
    rows, dates, skipped = [], [], []
    failed, last = getattr(closes, "failed", {}), last_price_dates(prev)
    for d in book["deals"]:
        t = d["target_ticker"]["value"]
        a = d["acquirer_ticker"]["value"] if d["exchange_ratio"]["value"] else None
        # A request that failed says nothing about the deal: keep it on the page with the true reason and the date of
        # its last price, never the price itself.
        lost = [(role, tk) for role, tk in (("target", t), ("acquirer", a)) if tk in failed]
        if lost:
            role, tk = lost[0]
            skipped.append({"id": d["id"], "reason": f"price download failed for {role} {tk} ({failed[tk]})",
                            "download_failed": True, "target_ticker": t, "target": d["target"]["value"],
                            "last_price_date": last.get(d["id"])})
            continue
        # A target with no recent close has usually closed and been delisted (BWMN, Nov 2026). Skip that one deal and
        # name it, so one finished deal never freezes the whole desk; the owner removes it from deals.json.
        gone = f"target {t}" if t not in closes else f"acquirer {a} of stock deal {t}" if a and a not in closes else None
        if gone:
            skipped.append({"id": d["id"], "reason": f"{gone}: no price data from Yahoo (closed or delisted?)",
                            "target_ticker": t, "target": d["target"]["value"], "last_price_date": last.get(d["id"])})
            continue
        for tk in (t, a) if a else (t,):
            px = closes[tk][1]
            if not isinstance(px, (int, float)) or not math.isfinite(px) or px <= 0:
                raise RefreshError(f"bad price for {tk}: {px!r}")
        if a and closes[a][0] != closes[t][0]:
            # a stock deal's offer value must use the acquirer's close from the same session as the target's
            raise RefreshError(f"price dates differ for {t} ({closes[t][0]}) and acquirer {a} ({closes[a][0]})")
        dates.append(closes[t][0])
        row = public_deal(d)
        row["calc"] = arb.compute(d, closes[t][1], closes[a][1] if a else None, today)
        row["calc"]["price_date"] = closes[t][0]
        rows.append(row)
    if book["deals"] and not rows:
        # every deal missing a price is a Yahoo problem, not a wave of closings: keep the last good page
        raise RefreshError("no deal has a price: " + "; ".join(s["reason"] for s in skipped[:5]))
    now = now or datetime.now(timezone.utc)
    return {"as_of": max(dates) if dates else None, "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "deals_as_of": book.get("as_of"), "about": book.get("about"), "close_date_rule": book.get("close_date_rule"),
            "unaffected_rule": book.get("unaffected_rule"), "disclaimer": DISCLAIMER, "deals": rows,
            "skipped": skipped}


def main(argv=None, fetch=yahoo_closes, out: Path = OUT, deals: Path = DEALS) -> int:
    try:
        book = json.loads(deals.read_text())
        try:
            closes = fetch(tickers_needed(book))
        except Exception as e:  # network, Yahoo or parsing trouble
            raise RefreshError(f"price download failed: {e}") from e
        try:
            prev = json.loads(out.read_text())
        except (OSError, ValueError):  # no page yet, or a broken one: only the last price dates are lost
            prev = {}
        page = build(book, closes, date.today(), prev=prev)
    except (RefreshError, OSError, ValueError, KeyError) as e:
        print(f"Arb refresh failed: {e}. site/data/arb.json was not changed.", file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(page, indent=1, allow_nan=False) + "\n"
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(text)
    os.replace(tmp, out)  # atomic: a crash never leaves a half-written arb.json
    print(f"arb.json: {len(page['deals'])} deals, prices as of {page['as_of']}")
    for s in page["skipped"]:
        # a GitHub Actions warning annotation, so a closed deal shows on the run page until it leaves deals.json
        print(f"::warning::Arb deal {s['id']} skipped: {s['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
