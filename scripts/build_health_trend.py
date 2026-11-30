"""Nightly data-health record and market-trend rollup, from the scan the pipeline just wrote.

    python scripts/build_health_trend.py              # after run_scan.py and export_site.py
    python scripts/build_health_trend.py --backfill   # rebuild both logs from every "Daily scan" commit in git

Writes data/health_log.csv and data/trend_log.csv (one row per scan date, a re-run replaces its own date) and the
site files site/data/health.json and site/data/trend.json. Health warnings are printed as GitHub ::warning::
annotations; they never fail the job. Not investment advice.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scanner import health, trend  # noqa: E402

SCAN = ROOT / "data" / "latest_scan.json"
HEALTH_LOG = ROOT / "data" / "health_log.csv"
TREND_LOG = ROOT / "data" / "trend_log.csv"
HEALTH_JSON = ROOT / "site" / "data" / "health.json"
TREND_JSON = ROOT / "site" / "data" / "trend.json"
DISCLAIMER = "A description of the market from the scan's own data, not a forecast. Not investment advice."
SITE_HEALTH_DAYS = 60


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _num(v):
    if v in ("", None):
        return None
    try:
        f = float(v)
    except ValueError:
        return v
    return int(f) if f.is_integer() and "." not in str(v) else f


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return [{k: _num(v) for k, v in r.items()} for r in csv.DictReader(fh)]


def upsert(path: Path, rows: list[dict]) -> list[dict]:
    """Merge rows into the log by date (a newer row for a date replaces the older one), sorted by date."""
    by = {r["date"]: r for r in read_log(path)}
    for r in rows:
        by[r["date"]] = r
    out = [by[d] for d in sorted(by)]
    cols = list(dict.fromkeys(k for r in out for k in r))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        w.writerows(out)
    return out


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(obj, indent=1, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def scans_from_git():
    """(scan dict, commit time) for every "Daily scan" commit of data/latest_scan.json, oldest first."""
    log = subprocess.run(["git", "log", "--reverse", "--format=%H %cI", "--grep=^Daily scan", "--", "data/latest_scan.json"],
                         cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    for line in filter(None, log):
        sha, when = line.split(" ", 1)
        raw = subprocess.run(["git", "show", f"{sha}:data/latest_scan.json"], cwd=ROOT, capture_output=True,
                             check=True).stdout
        yield json.loads(raw), datetime.fromisoformat(when)


def publish(latest_scan: dict, health_rows: list[dict], trend_rows: list[dict]) -> dict:
    h = health_rows[-1] if health_rows else None
    _write_json(HEALTH_JSON, {
        "latest": h,
        "history": [{k: r.get(k) for k in ("date", "status", "price_share", "fundamentals_share", "scored_share",
                                           "fetch_failed", "lag_hours", "warnings")} for r in health_rows[-SITE_HEALTH_DAYS:]],
        "thresholds": {"price_share": health.MIN_PRICE_SHARE, "fundamentals_share": health.MIN_FUNDAMENTALS_SHARE,
                       "lag_hours": health.MAX_LAG_HOURS},
    })
    t = trend.build(latest_scan)
    page = {"asof": t["date"], "regime": t["regime"], "read": trend.read_out(trend_rows), "us": t["us"],
            "groups": t["groups"], "sectors": t["sectors"], "indexes": t["indexes"], "history": trend_rows,
            "disclaimer": DISCLAIMER}
    _write_json(TREND_JSON, page)
    return page


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backfill", action="store_true", help="rebuild both logs from git history first")
    a = ap.parse_args(argv)
    if a.backfill:
        hs, ts = [], []
        for scan, when in scans_from_git():
            if not scan.get("table"):
                continue
            hs.append(health.build(scan, when))
            ts.append(trend.history_row(trend.build(scan)))
        upsert(HEALTH_LOG, hs)
        upsert(TREND_LOG, ts)
        print(f"backfilled {len({r['date'] for r in hs})} scan dates from git")
    scan = json.loads(SCAN.read_text(encoding="utf-8"))
    hrow = health.build(scan, _now() if not a.backfill else None)
    if a.backfill:  # keep the commit-time lag the backfill found for this date
        hrow = next((r for r in read_log(HEALTH_LOG) if r["date"] == scan["date"]), hrow)
    health_rows = upsert(HEALTH_LOG, [hrow])
    trend_rows = upsert(TREND_LOG, [trend.history_row(trend.build(scan))])
    page = publish(scan, health_rows, trend_rows)
    print(f"health {hrow['date']}: {hrow['status']}" + (f" ({hrow['warnings']})" if hrow["warnings"] else ""))
    print(f"trend {page['asof']}: {page['regime']}, {page['us']['above_200']}% of US stocks above their 200-day average,"
          f" breadth {page['read']['direction']}")
    if hrow["warnings"] and os.environ.get("GITHUB_ACTIONS"):
        for w in str(hrow["warnings"]).split("; "):
            print(f"::warning title=Data health::{w}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
