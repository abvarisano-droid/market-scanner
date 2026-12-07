"""Refresh the Russell 2000 list (data/universe/russell2000.csv) from the iShares IWM holdings file.

    python scripts/refresh_russell.py                     # try the live download
    python scripts/refresh_russell.py --file IWM_holdings.csv   # use a file saved from the IWM fund page
    python scripts/refresh_russell.py --file IWM_holdings.csv --dry-run

The file is checked the same way the nightly scan checks a live pull (a real holdings CSV with at least
MIN_RUSSELL US equities) and the old list is kept when it fails. Prints the as-of date and what changed.
No network with --file.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner import universe  # noqa: E402


def load_file(path: Path) -> tuple[str, list[dict]]:
    text = path.read_bytes().decode("utf-8-sig", errors="replace")
    if universe.looks_like_html(text):
        raise ValueError(f"{path} is a web page, not the holdings CSV")
    asof, rows = universe.parse_ishares_holdings(text)
    if len(rows) < universe.MIN_RUSSELL:
        raise ValueError(f"only {len(rows)} equities in {path} (need {universe.MIN_RUSSELL}), keeping the old list")
    return asof, rows


def main(argv=None, cache: Path | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--file", type=Path, help="holdings CSV saved from the IWM fund page")
    ap.add_argument("--dry-run", action="store_true", help="check and compare only, write nothing")
    a = ap.parse_args(argv)
    cache = cache or universe.RUSSELL_CACHE
    old_asof, old = universe.read_russell_cache(cache)
    try:
        if a.file:
            asof, rows = load_file(a.file)
        else:
            if a.dry_run:
                print("--dry-run needs --file (a live pull writes the cache when it works)")
                return 2
            asof, tickers = universe.fetch_russell(cache)
            rows = [{"ticker": t} for t in tickers]
    except Exception as exc:
        print(f"Russell 2000 refresh failed: {exc}. The list as of {old_asof or 'none'} is unchanged.")
        return 1
    new = [r["ticker"] for r in rows]
    added, removed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
    print(f"IWM holdings as of {asof or 'unknown'}: {len(new)} US equities (was {len(old)} as of {old_asof or 'none'}).")
    print(f"Added {len(added)}: {', '.join(added[:20])}{' ...' if len(added) > 20 else ''}")
    print(f"Removed {len(removed)}: {', '.join(removed[:20])}{' ...' if len(removed) > 20 else ''}")
    if a.file and not a.dry_run:
        universe.write_russell_cache(asof, rows, cache)
        print(f"Wrote {cache}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
