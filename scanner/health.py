"""Per-run data health: how much of the universe the nightly scan actually saw, and whether to trust tonight's data.

One row per scan date, built only from the scan's own output (data/latest_scan.json), so old scans can be scored
from git history too. A bad data night shows up here instead of hiding inside a "successful" run (Nov 2026: Yahoo
throttling left 60% of stocks without fundamentals and nothing reported it).

Warnings never fail the scan. They are shown on the site and as GitHub annotations.
"""
from __future__ import annotations

from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")

# below these the run is flagged "warn" (shares are 0 to 1)
MIN_PRICE_SHARE = 0.95        # stocks with price data / universe
MIN_FUNDAMENTALS_SHARE = 0.80  # stocks with any fundamentals / stocks that passed the price checks
MAX_STALE_SHARE = 0.20        # stocks whose fundamentals came from an old cached row / stocks that passed
MAX_LAG_HOURS = 20           # hours from the 16:00 New York close to the run

DROP_KEYS = ("no data", "short history", "stale", "bad values", "illiquid")


def _share(a, b):
    return round(a / b, 3) if b else None


def lag_hours(market_date: str, generated_at: datetime) -> float:
    close = datetime.combine(date.fromisoformat(market_date), dtime(16, 0), NY)
    return round((generated_at - close).total_seconds() / 3600, 1)


def build(scan: dict, generated_at: datetime | None = None) -> dict:
    f = (scan.get("funnel") or {}).get("mispricing") or {}
    table = scan.get("table") or []
    universe, with_data = f.get("universe") or 0, f.get("with_data") or 0
    passed, scored = f.get("passed_checks") or len(table), f.get("scored") or 0
    has_fund = sum(1 for r in table if r.get("sector") or r.get("marketCap") or r.get("forwardPE") is not None)
    fetch = (scan.get("fetch") or {}).get("fundamentals") or {}
    dropped = (scan.get("technical") or {}).get("dropped") or (scan.get("funnel") or {}).get("dropped") or {}

    row = {
        "date": scan.get("date"),
        "universe": universe,
        "with_data": with_data,
        "passed_checks": passed,
        "scored": scored,
        "picks": f.get("picks"),
        "price_share": _share(with_data, universe),
        "fundamentals_share": _share(has_fund, passed),
        "scored_share": _share(scored, passed),
        "fetch_failed": fetch.get("failed"),        # None for scans before the fetch counts existed
        "fetch_recovered": fetch.get("recovered"),
        **{"dropped_" + k.replace(" ", "_"): int(dropped.get(k) or 0) for k in DROP_KEYS},
        "dropped_baskets": len(scan.get("dropped_baskets") or []),
        "generated_at": generated_at.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if generated_at else None,
        "lag_hours": lag_hours(scan["date"], generated_at) if generated_at and scan.get("date") else None,
    }
    warn = []
    if row["price_share"] is not None and row["price_share"] < MIN_PRICE_SHARE:
        warn.append(f"price data for only {row['price_share']:.0%} of the universe")
    if row["fundamentals_share"] is not None and row["fundamentals_share"] < MIN_FUNDAMENTALS_SHARE:
        warn.append(f"fundamentals for only {row['fundamentals_share']:.0%} of checked stocks; "
                    "the Mispricing lens saw part of the market")
    stale = fetch.get("stale") or 0  # rows Yahoo would not refresh tonight, served from the cache (up to 14 days old)
    if passed and stale / passed > MAX_STALE_SHARE:
        warn.append(f"fundamentals for {stale} stocks are from the cache, up to 14 days old (Yahoo did not answer)")
    if row["dropped_baskets"]:
        warn.append(f"{row['dropped_baskets']} index basket(s) dropped")
    for fb in scan.get("universe_fallbacks") or []:  # an index list from a backup source is a partial or old universe
        src = f"cached list from {fb.get('asof') or 'an unknown date'}" if fb.get("source") == "cache" else "built-in backup basket"
        warn.append(f"{fb.get('name')} list from a {src} ({fb.get('count')} names), live source failed"
                    + ("; cache is stale" if fb.get("stale") else ""))
    if row["lag_hours"] is not None and row["lag_hours"] > MAX_LAG_HOURS:
        warn.append(f"ran {row['lag_hours']:.0f} hours after the close")
    row["status"] = "warn" if warn else "ok"
    row["warnings"] = "; ".join(warn)
    return row
