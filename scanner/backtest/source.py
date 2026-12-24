"""Where bars come from. The only module that knows about a data vendor.

A bars file is {ticker: [[date, open, high, low, close, volume], ...]}, or that under "bars" beside a
"source" note that the report repeats. To add a vendor, write its bars to such a file and pass --bars.

Yahoo is never asked unless the caller says so. Its terms bar automated collection without permission, and
its adjusted prices change after every dividend, so a second download of the same dates can differ. What it
returns stays in the git-ignored cache and must not be committed.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path

from scanner.backtest import config
from scanner.backtest.bars import DataError
from scanner.paper import bars_fetch

CACHE = config.ROOT / "data" / "cache" / "backtest"


def _need(bars, tickers):
    gone = [t for t in tickers if t not in bars]
    if gone:
        raise DataError(f"no bars for {', '.join(gone)}")


def load(tickers, end: str, path=None, yahoo=False, cache_dir=CACHE, fetch=bars_fetch.fetch_bars,
         today=None) -> tuple[dict, str]:
    """(bars, where they came from) for every ticker: from a bars file, else the cache, else Yahoo if allowed."""
    tickers = sorted(set(tickers))
    if path is None:
        today = today or date.today().isoformat()
        if end >= today:
            raise DataError(f"--to {end} must be before today ({today}): that day's bar may not be final")
        key = hashlib.sha256(",".join([end, *tickers]).encode("utf-8")).hexdigest()[:16]
        path = Path(cache_dir) / f"bars-{end}-{key}.json"
        if not path.exists():
            if not yahoo:
                raise DataError("no cached bars for these names and dates: give a file with --bars, or --yahoo to "
                                "download (read the note on Yahoo's terms in scanner/backtest/source.py first)")
            got = fetch(tickers, end, period="max")
            _need(got, tickers)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"source": f"Yahoo through yfinance, pulled {today}", "bars": got}),
                            encoding="utf-8")
    held = json.loads(Path(path).read_text(encoding="utf-8"))
    note = f"file {Path(path).name}"
    if set(held) == {"source", "bars"}:
        note, held = held["source"], held["bars"]
    _need(held, tickers)
    return {t: held[t] for t in tickers}, note
