"""Honest hit-rate stats for the public track record.

Every hit rate comes with its sample size n and a 95 percent Wilson interval, because a handful of
calls says little. Calls logged on the same day share market conditions, so the real uncertainty is
wider than the interval shows.
"""
from __future__ import annotations

import math

Z95 = 1.96


def wilson(hits: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    if n <= 0:
        return None
    p = hits / n
    d = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / d
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, centre - half), min(1.0, centre + half)


def interval_pct(rate: float | None, n: int) -> dict:
    """{hits, ci_low_pct, ci_high_pct} for a hit rate (share 0 to 1) over n graded calls."""
    if not n or rate is None:
        return {"hits": 0, "ci_low_pct": None, "ci_high_pct": None}
    hits = int(round(rate * n))
    lo, hi = wilson(hits, n)
    return {"hits": hits, "ci_low_pct": round(100 * lo, 1), "ci_high_pct": round(100 * hi, 1)}


# A call is graded against SPY with no trading cost, so a call that beat SPY by 0.1 point would count as a win
# that a real trade loses. A hit has to beat SPY by more than a round trip at the dearer cost tier the backtester
# and the paper book use (15 basis points a side, scanner.paper.config).
ROUND_TRIP_COST = 2 * 15 / 10000.0

# The counting rule. 1: every graded call, any excess above zero is a hit. 2: each bet once, a hit pays for the round
# trip, and a stock that stops trading is graded at its last real close. New weekly snapshots carry the number.
RULE_VERSION = 2
RULE_DATE = "2026-12-29"  # SET THIS to the day version 2 goes live: the track record page prints it


def is_hit(excess: float) -> bool:
    """True when the call's excess return over SPY (already signed for Bearish) is more than the round-trip cost."""
    return bool(excess > ROUND_TRIP_COST)


def independent(calls: list[dict], window: int, day_after) -> list[int]:
    """Indices of the calls that count once each: a call on the same ticker in the same direction whose entry falls
    inside the window of a call already counted is the same bet again, not a new one (a name called on 28 days in a
    row is about one 20 day result, not 28). calls hold ticker, call and entry_date; day_after(day, n) is the
    trading day n sessions after day. The first call of each run of repeats is kept."""
    order = sorted(range(len(calls)), key=lambda i: (str(calls[i]["entry_date"])[:10], i))
    free_from, keep = {}, []
    for i in order:
        c = calls[i]
        key, start = (c["ticker"], c["call"]), str(c["entry_date"])[:10]
        if key in free_from and start < free_from[key]:
            continue
        free_from[key] = day_after(start, window)
        keep.append(i)
    return sorted(keep)


def headline_rate(graded, misses):
    """Repeat filtering can select different bets, so compare the actual figures."""
    return min((v for v in (graded, misses) if v is not None), default=None)


def rate_fields(card, h):
    """Percentages for both exports. The graded sample still owns the interval and hit count."""
    def percent(key):
        value = card.get(key)
        return None if value is None else round(100 * value, 1)

    graded = percent(f"hit_rate_{h}")
    misses = percent(f"hit_rate_if_misses_{h}")
    out = {"headline_hit_rate_pct": headline_rate(graded, misses), "hit_rate_pct": graded,
           "ungradable": card.get(f"ungradable_{h}", 0)}
    if misses is not None:
        out["hit_rate_if_misses_pct"] = misses
    return out


def rate_display(graded, misses, count):
    """Visible primary percentage and smaller comparison, mirrored by ANSWER.hitRate."""
    def pct(value):
        return "n/a" if value is None else f"{value:g}%"

    main = headline_rate(graded, misses)
    if not count or misses is None:
        return pct(main), ""
    if main == misses:
        return pct(main), f"({pct(graded)} without the {count} that could not be graded)"
    return pct(main), f"({pct(misses)} if the {count} that could not be graded counted as misses)"
