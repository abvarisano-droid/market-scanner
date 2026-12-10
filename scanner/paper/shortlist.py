"""The 30-name long-only shortlist built from data/latest_scan.json, and the rules arm's top ten.

Pure code, no network. A name needs both a short-term and a swing score, a market cap at or above
the liquid threshold and a price at or above MIN_PRICE. Ranking is the mean of the two scores,
ties by ticker, at most MAX_PER_SECTOR names per sector.

The scan has no ATR or dollar volume, so real runs pass ``bars`` ({ticker: bars}) and ``as_of``
(the scan date): ``atr`` is then the Wilder ATR14 of the real bars, ``dollar_adv`` is the 20 day
mean of close times volume, and a name with dollar_adv below config.LIQUID_MIN_DOLLAR_ADV, or with
missing or too few bars, is dropped before ranking. Without ``bars`` (offline dry run and old
tests only) ``atr`` is a proxy (price times the 63 day annualised volatility over sqrt(252), about
one daily sigma) and ``dollar_adv`` is None, so costs use the conservative 15 bps.
"""
from __future__ import annotations

import math

from scanner.paper import bars_stats, config

SIGNAL_FIELDS = ("chg_1d", "chg_5d", "chg_1m", "chg_3m", "rsi", "pct_from_high", "vol_ratio", "volatility")


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _score(block, ticker):
    return _num((block.get(ticker) or {}).get("score"))


def build_shortlist(scan: dict, size: int = config.SHORTLIST_SIZE, per_sector: int = config.MAX_PER_SECTOR,
                    bars: dict | None = None, as_of: str | None = None) -> list[dict]:
    scores = (scan.get("technical") or {}).get("scores") or {}
    st, sw = scores.get("short_term") or {}, scores.get("swing") or {}
    cands = []
    for row in scan.get("table") or []:
        t = row.get("ticker")
        a, b = _score(st, t), _score(sw, t)
        cap, price = _num(row.get("marketCap")), _num(row.get("price"))
        if not t or a is None or b is None or cap is None or price is None:
            continue
        if cap < config.LIQUID_MIN_MARKET_CAP or price < config.MIN_PRICE:
            continue
        signals = {"short_term_score": a, "swing_score": b}
        for f in SIGNAL_FIELDS:
            v = _num(row.get(f))
            if v is not None:
                signals[f] = round(v, 4)
        if bars is not None:
            atr = bars_stats.wilder_atr(bars.get(t), as_of=as_of)
            adv = bars_stats.dollar_adv(bars.get(t), as_of=as_of)
            if atr is None or adv is None or atr <= 0 or adv < config.LIQUID_MIN_DOLLAR_ADV:
                continue
        else:
            vol = _num(row.get("volatility"))
            atr = price * vol / math.sqrt(252) if vol and vol > 0 else price * 0.02
            adv = None
        cands.append({"ticker": t, "sector": row.get("sector") or "Unknown", "score": round((a + b) / 2, 4),
                      "signals": signals, "market_cap": cap, "price": price, "atr": atr, "dollar_adv": adv})
    cands.sort(key=lambda e: (-e["score"], e["ticker"]))
    out, per = [], {}
    for e in cands:
        if per.get(e["sector"], 0) >= per_sector:
            continue
        per[e["sector"]] = per.get(e["sector"], 0) + 1
        out.append(e)
        if len(out) >= size:
            break
    return out


def rules_picks(shortlist: list[dict], n: int = config.RULES_TOP_N) -> list[dict]:
    """The rules arm: the top n of the shortlist by code. No model, no confidence."""
    return [{"ticker": e["ticker"], "thesis": f"Rules v{config.RULES_VERSION}: rank {i} by mean short-term and swing score.",
             "signals_cited": ["short_term_score", "swing_score"], "confidence": None,
             "invalidation": "stop at 1.5 ATR below entry or 5 sessions held", "source": "rules"}
            for i, e in enumerate(shortlist[:n], start=1)]
