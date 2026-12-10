"""Daily bar fetcher for ``python -m scanner.paper.run --bars PATH``.

Source: yfinance through scanner.data.prices (Yahoo, no key). Output shape, the one run.py and
bars_stats.py read: {ticker: [[date, open, high, low, close, volume], ...]} with ISO date strings,
strictly ascending, finite numbers. Bars dated after ``as_of`` are dropped so nothing later can leak
into a decision. Days the market was closed (weekends, holidays) are simply absent from Yahoo's data.

    python -m scanner.paper.bars_fetch --scan data/latest_scan.json --out data/paper/bars/latest.json
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from datetime import date
from pathlib import Path

import pandas as pd

COLUMNS = ("Open", "High", "Low", "Close", "Volume")


def _flat(df: pd.DataFrame) -> pd.DataFrame:
    """Plain Open..Volume columns, whichever level of a MultiIndex holds them."""
    if isinstance(df.columns, pd.MultiIndex):
        for lvl in range(df.columns.nlevels):
            if "Close" in df.columns.get_level_values(lvl):
                df = df.copy()
                df.columns = df.columns.get_level_values(lvl)
                break
    return df


def _iso(ts) -> str:
    return pd.Timestamp(ts).date().isoformat()


def to_bars(frames: dict, as_of: str | None = None) -> dict:
    """Convert {ticker: OHLCV DataFrame} to the bars shape; tickers left with no bars are dropped."""
    out = {}
    for ticker, df in frames.items():
        df = _flat(df)
        if df is None or df.empty or any(c not in df.columns for c in COLUMNS):
            continue
        rows = {}
        for ts, rec in zip(df.index, df[list(COLUMNS)].itertuples(index=False, name=None)):
            vals = [float(v) if v is not None and not isinstance(v, str) else math.nan for v in rec]
            if not all(math.isfinite(v) for v in vals):
                continue
            d = _iso(ts)
            if as_of is not None and d > as_of:
                continue
            rows[d] = [d, *vals]
        if rows:
            out[ticker] = [rows[d] for d in sorted(rows)]
    return out


def _is_iso(s) -> bool:
    if not isinstance(s, str):
        return False
    try:
        return date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def validate_bars(bars) -> None:
    """Raise ValueError unless bars is a non-empty {ticker: non-empty rows} of well formed bars."""
    if not isinstance(bars, dict) or not bars:
        raise ValueError("bars must be a non-empty dict {ticker: [[date,o,h,l,c,v],...]}")
    for t, rows in bars.items():
        if not isinstance(rows, list) or not rows:
            raise ValueError(f"{t}: bars must be a non-empty list")
        prev = None
        for r in rows:
            if not isinstance(r, (list, tuple)) or len(r) != 6:
                raise ValueError(f"{t}: every bar needs 6 items [date,o,h,l,c,v], got {r!r}")
            if not _is_iso(r[0]):
                raise ValueError(f"{t}: bad ISO date {r[0]!r}")
            for v in r[1:]:
                if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
                    raise ValueError(f"{t} {r[0]}: non-finite or non-numeric value {v!r}")
            if prev is not None and r[0] <= prev:
                raise ValueError(f"{t}: dates must be strictly ascending ({prev} then {r[0]})")
            prev = r[0]


def fetch_bars(tickers, as_of: str, period: str = "6mo", prices_fn=None) -> dict:
    """Download, convert and validate bars up to ``as_of``. ValueError when nothing usable comes back."""
    if prices_fn is None:
        from scanner.data import prices as prices_fn
    bars = to_bars(prices_fn(list(tickers), period), as_of=as_of)
    if not bars:
        raise ValueError(f"no bars returned for {len(list(tickers))} tickers up to {as_of}")
    validate_bars(bars)
    return bars


def scan_tickers(scan: dict) -> list[str]:
    seen = []
    for row in scan.get("table") or []:
        t = row.get("ticker")
        if t and t not in seen:
            seen.append(t)
    return seen


def main(argv=None, prices_fn=None) -> int:
    ap = argparse.ArgumentParser(description="Fetch daily bars for every ticker in a scan, for run.py --bars")
    ap.add_argument("--scan", required=True, help="scan JSON, e.g. data/latest_scan.json")
    ap.add_argument("--out", required=True, help="bars JSON to write, e.g. data/paper/bars/latest.json")
    ap.add_argument("--as-of", help="last bar date to keep (default: the scan's date)")
    a = ap.parse_args(argv)
    scan = json.loads(Path(a.scan).read_text(encoding="utf-8"))
    as_of = a.as_of or scan.get("date")
    tickers = scan_tickers(scan)
    if not as_of or not tickers:
        print("no bars fetched: the scan has no date or no tickers", file=sys.stderr)
        raise SystemExit(1)
    try:
        bars = fetch_bars(tickers, as_of, prices_fn=prices_fn)
    except ValueError as exc:
        print(f"no bars fetched: {exc}", file=sys.stderr)
        raise SystemExit(1)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(bars), encoding="utf-8")
    print(f"wrote bars for {len(bars)} of {len(tickers)} tickers to {out} (as of {as_of})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
