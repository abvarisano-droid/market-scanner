"""Independent paper-book ledger from data/paper/rules/v2.0.json. Not a copy of book.py.

Market opening hours are public exchange facts (Yahoo suffix -> zone and local open).
ATR, dollar volume, calendars and the 15 bp cost function are shared project primitives,
not the book's settle/decide/equity code.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from scanner import calendars
from scanner.labels import BEARISH, BULLISH, normalize
from scanner.paper import bars_stats, config, costs, nyse_calendar

ROOT = Path(__file__).resolve().parents[1]
RULES = json.loads((ROOT / "data/paper/rules/v2.0.json").read_text(encoding="utf-8"))
VIEWS = ("mispricing", "swing", "short_term")
# Split-size band used elsewhere in this repo for an unadjusted gap (sim.py / backtester).
SPLIT_LO, SPLIT_HI = 0.45, 2.2
BPS = RULES["cost_bps_per_side"]
OPENS = {
    "": ("America/New_York", "09:30"), "TO": ("America/Toronto", "09:30"), "SA": ("America/Sao_Paulo", "10:00"),
    "L": ("Europe/London", "08:00"), "DE": ("Europe/Berlin", "09:00"), "PA": ("Europe/Paris", "09:00"),
    "AS": ("Europe/Amsterdam", "09:00"), "MC": ("Europe/Madrid", "09:00"), "MI": ("Europe/Rome", "09:00"),
    "HE": ("Europe/Helsinki", "10:00"), "T": ("Asia/Tokyo", "09:00"), "HK": ("Asia/Hong_Kong", "09:30"),
    "SS": ("Asia/Shanghai", "09:30"), "NS": ("Asia/Kolkata", "09:15"), "AX": ("Australia/Sydney", "10:00"),
    "KS": ("Asia/Seoul", "09:00"), "KQ": ("Asia/Seoul", "09:00"),
}


def _utc(text):
    dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def open_utc(sfx, d):
    zone, hhmm = OPENS[sfx]
    return datetime.combine(d, time.fromisoformat(hhmm), ZoneInfo(zone)).astimezone(timezone.utc)


def sessions_from(sfx, d):
    while calendars.covers(sfx, d):
        if calendars.is_session(sfx, d):
            yield d
        d += timedelta(days=1)


def entry_day(ticker, published):
    sfx = calendars.suffix(ticker)
    if sfx not in OPENS:
        return None
    for d in sessions_from(sfx, published.date() - timedelta(days=1)):
        if open_utc(sfx, d) > published:
            return d.isoformat()
    return None


def strength(p):
    mis = p["lens"] in ("", "mispricing")
    raw = p.get("confidence" if mis else "score")
    if raw is None or str(raw) in ("", "nan"):
        return None
    x = float(raw)
    return round(x if mis or normalize(p["call"]) == BULLISH else 100.0 - x, 2)


def tie(scan, ticker, view):
    return hashlib.sha256(f"{scan}|{ticker}|{view}|v{RULES['version']}".encode()).hexdigest()


def bar_on(rows, d):
    return next((b for b in rows if b[0] == d and min(b[1:5]) > 0), None)


def net_return(pos, price):
    bps, long = pos["cost_bps"], pos["side"] == "long"
    entry = costs.apply_cost(pos["entry_price"], "buy" if long else "sell", bps)
    out = costs.apply_cost(price, "sell" if long else "buy", bps)
    return (out - entry) / entry if long else (entry - out) / entry


def split_factor(pos, bars):
    """How the feed now prints the recorded entry bar, or None if the change is not a split."""
    bar = bar_on(bars.get(pos["ticker"], []), pos["entry_session"])
    if not bar or "entry_close" not in pos:
        return 1.0
    fo, fc = bar[1] / pos["entry_price"], bar[4] / pos["entry_close"]
    if abs(fo - 1) <= 0.01 and abs(fc - 1) <= 0.01:
        return 1.0
    if abs(fo - 1) > 0.01 and abs(fo / fc - 1) <= 0.01:
        return fo
    return None


class Shadow:
    """In-memory books. One DECISION can fill, split, exit or void; cash is start plus closed pnl
    minus notional still tied up in open trades."""

    def __init__(self):
        self.pending = []   # decisions not filled or void
        self.open = []      # filled, not exited
        self.closed = []    # exit dicts
        self.voided = []
        self.skips = []
        self.held_tickers = set()
        self.done_scans = set()
        self.last_close = {}  # (ticker, entry) -> (date, price, basis)
        self.sessions = None
        self.scan_days = None
        self.entries = None
        self.start_equity = RULES["start_equity"]

    def boot(self, now):
        days = nyse_calendar.sessions(nyse_calendar.next_session(now.date()), RULES["live_sessions"])
        self.sessions = days
        self.scan_days = [nyse_calendar.add_sessions(days[0], -1)] + days[:-1]
        self.entries = (days[0], days[-1])

    def cash(self):
        tied = sum(p["notional"] for p in self.open)
        return self.start_equity + sum(t["pnl"] for t in self.closed) - tied

    def equity(self, bars, through):
        total = self.start_equity + sum(t["pnl"] for t in self.closed)
        for p in self.open:
            mark = self._mark(p, bars, through)
            entry = costs.apply_cost(p["entry_price"], "buy" if p["side"] == "long" else "sell", p["cost_bps"])
            gain = p["notional"] * (mark - entry) / entry * (1 if p["side"] == "long" else -1)
            if p.get("history_unclear"):
                gain = min(gain, 0.0)
            total += gain
        return total

    def _mark(self, p, bars, through):
        factor = split_factor(p, bars)
        held = [b for b in bars.get(p["ticker"], []) if p["entry_session"] <= b[0] <= through and min(b[1:5]) > 0]
        key = (p["ticker"], p["entry_session"])
        if key in self.last_close:
            day, price, basis = self.last_close[key]
            price = price * p["entry_price"] / basis
        else:
            day, price = p["entry_session"], p.get("entry_close", p["entry_price"])
        if held and (held[-1][0] >= day or day > through):
            price = held[-1][4] / (factor or 1.0)
        return price

    def remember(self, bars, today):
        for p in self.open:
            if p.get("history_unclear"):
                continue
            held = [b for b in bars.get(p["ticker"], []) if p["entry_session"] <= b[0] < today and min(b[1:5]) > 0]
            if held:
                self.last_close[(p["ticker"], p["entry_session"])] = (
                    held[-1][0], held[-1][4], p["entry_price"])

    def night(self, picks, published, bars, now, priced=True):
        today = now.date().isoformat()
        seen = {t: [b for b in v if b[0] < today] for t, v in bars.items()}
        self._settle(seen, published, now)
        self._decide(picks, published, seen, now, priced)
        self.remember(seen, today)
        self.held_tickers = {p["ticker"] for p in self.open + self.pending}

    def _equity_before(self, bars, day, overnight):
        through = (date.fromisoformat(day) - timedelta(days=1)).isoformat()
        total = self.start_equity + sum(t["pnl"] for t in self.closed if t["exit_session"] <= through)
        already = {(t["ticker"], t["entry_session"]) for t in self.closed if t["exit_session"] <= through}
        seen = set()
        for p in overnight:
            key = (p["ticker"], p["entry_session"])
            if key in seen or key in already or p["entry_session"] > through:
                continue
            seen.add(key)
            mark = self._mark(p, bars, through)
            entry = costs.apply_cost(p["entry_price"], "buy" if p["side"] == "long" else "sell", p["cost_bps"])
            gain = p["notional"] * (mark - entry) / entry * (1 if p["side"] == "long" else -1)
            if p.get("history_unclear"):
                gain = min(gain, 0.0)
            total += gain
        return total

    def _settle(self, bars, published, now):
        today = now.date().isoformat()
        still, just_closed = [], []
        for pos in self.open:
            self._maybe_restate(pos, bars)
            result = self._walk(pos, bars, today)
            if result:
                just_closed.append((pos, result))
                self.closed.append(result)
            else:
                still.append(pos)
        pending, filled_today = [], []
        for pos in sorted(self.pending, key=lambda p: (p["entry_session"], p["rank"])):
            d, ticker = pos["entry_session"], pos["ticker"]
            key = (pos["scan"], ticker, pos["lens"], pos["run_id"])
            said = published.get(key) or _utc(pos["published_at"])
            if said >= open_utc(calendars.suffix(ticker), date.fromisoformat(d)):
                self.voided.append({**pos, "reason": "published after the planned open"})
                continue
            if d >= today:
                pending.append(pos)
                continue
            bar = bar_on(bars.get(ticker, []), d)
            if bar is None:
                if self._no_entry(pos, bars, d, today):
                    self.voided.append({**pos, "reason": f"no usable bar on the entry session {d}"})
                else:
                    pending.append(pos)
                continue
            before = [b for b in bars.get(ticker, []) if b[0] < d]
            if before and before[-1][4] > 0 and not SPLIT_LO <= bar[1] / before[-1][4] <= SPLIT_HI:
                self.voided.append({**pos, "reason": "split suspected: the open is a split's size away from the last close"})
                continue
            day_before = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
            atr = bars_stats.wilder_atr(bars.get(ticker, []), RULES["atr_period"], as_of=day_before)
            if not atr:
                self.voided.append({**pos, "reason": f"no ATR{RULES['atr_period']}: not enough bars before the entry"})
                continue
            # Fill is at the open of d, so cap and size use overnight equity; a trade that
            # leaves during session d was still on the book at that open.
            money = self._equity_before(bars, d, still + [p for p, _ in just_closed] + filled_today)
            size = money * RULES["weight"]
            live, seen_live = [], set()
            for p in still + filled_today + [p for p, r in just_closed if r["exit_session"] >= d]:
                key = (p["ticker"], p["entry_session"])
                if key in seen_live or p["entry_session"] > d:
                    continue
                seen_live.add(key)
                live.append(p)
            gross = sum(p["notional"] for p in live)
            if gross + size > money * RULES["gross_cap"] + 1e-6:
                self.voided.append({**pos, "reason": "gross cap: 100 percent of equity is already invested"})
                continue
            sign = 1 if pos["side"] == "long" else -1
            fill = {
                **pos,
                "entry_price": bar[1],
                "entry_close": bar[4],
                "atr": round(atr, 6),
                "notional": round(size, 6),
                "cost_bps": BPS,
                "stop": round(bar[1] - sign * RULES["stop_atr"] * atr, 6),
                "target": round(bar[1] + sign * RULES["target_atr"] * atr, 6),
            }
            result = self._walk(fill, bars, today)
            filled_today.append(fill)
            if result:
                just_closed.append((fill, result))
                self.closed.append(result)
            else:
                still.append(fill)
        self.open = still
        self.pending = pending
        self.held_tickers = {p["ticker"] for p in self.open + self.pending}

    def _no_entry(self, pos, bars, d, today):
        held = bars.get(pos["ticker"], [])
        sfx = calendars.suffix(pos["ticker"])
        later = sum(1 for x in sessions_from(sfx, date.fromisoformat(d)) if d < x.isoformat() < today)
        return later > RULES["max_hold_sessions"] or (held and held[-1][0] >= d)

    def _maybe_restate(self, pos, bars):
        if pos.get("history_unclear"):
            return
        factor = split_factor(pos, bars)
        if factor == 1.0:
            return
        if factor is None:
            pos["history_unclear"] = True
            return
        for k in ("entry_price", "entry_close", "atr", "stop", "target"):
            pos[k] = round(pos[k] * factor, 6)
        pos["factor"] = round(factor, 8)

    def _walk(self, pos, bars, today):
        sfx = calendars.suffix(pos["ticker"])
        sign = 1 if pos["side"] == "long" else -1
        stop, target = pos["stop"], pos["target"]
        key = (pos["ticker"], pos["entry_session"])
        if key in self.last_close:
            mark_day, mark, basis = self.last_close[key]
            mark = mark * pos["entry_price"] / basis
        else:
            mark_day, mark = pos["entry_session"], pos.get("entry_close", pos["entry_price"])
        held = missing = 0
        last, flags = mark, {}
        for d0 in sessions_from(sfx, date.fromisoformat(pos["entry_session"])):
            d, held = d0.isoformat(), held + 1
            if d >= today:
                return None
            bar = bar_on(bars.get(pos["ticker"], []), d)
            price = why = None
            if bar is None and d <= mark_day:
                missing, last = 0, mark
            elif bar is None:
                missing += 1
                if missing >= RULES["price_stopped_sessions"]:
                    price, why = last, "price stopped"
            else:
                o, h, low, c = bar[1:5]
                if held > 1 and last and not SPLIT_LO <= o / last <= SPLIT_HI:
                    flags = {"split_suspected": True}
                missing, last = 0, c
                worst, best = (low, h) if sign > 0 else (h, low)
                if held > RULES["max_hold_sessions"]:
                    price, why = o, "time"
                elif held > 1 and (o - stop) * sign <= 0:
                    price, why = o, "gap_stop"
                elif held > 1 and (o - target) * sign >= 0:
                    price, why = target, "gap_target"
                elif (worst - stop) * sign <= 0:
                    price, why = stop, "stop"
                elif (best - target) * sign >= 0:
                    price, why = target, "target"
                elif held == RULES["max_hold_sessions"]:
                    price, why = c, "time"
            if why:
                ret = net_return(pos, price)
                if pos.get("history_unclear"):
                    flags["history_unclear"] = True
                # Rules only say a split-size move is flagged. They do not say to zero a win.
                return {
                    "ticker": pos["ticker"], "side": pos["side"], "lens": pos.get("lens"),
                    "entry_session": pos["entry_session"], "exit_session": d, "exit_price": price,
                    "entry_price": pos["entry_price"], "notional": pos["notional"],
                    "reason": why, "return": round(ret, 8), "pnl": round(pos["notional"] * ret, 6),
                    **flags,
                }
        return None

    def _short_refusal(self, ticker, side, bars, today):
        """US shorts: last close and 20-day dollar volume from bars dated before the UTC date of the night."""
        if side != "short" or calendars.suffix(ticker):
            return None
        held = [b for b in bars.get(ticker, []) if b[0] < today]
        price = held[-1][4] if held else None
        volume = bars_stats.dollar_adv(held, 20)
        if price is None or volume is None:
            return "short refused: price or 20 day dollar volume cannot be measured"
        if price < config.MIN_PRICE:
            return f"short refused: price under {config.MIN_PRICE:g} dollars"
        if volume < config.LIQUID_MIN_DOLLAR_ADV:
            return f"short refused: 20 day mean dollar volume under {config.LIQUID_MIN_DOLLAR_ADV / 1e6:g} million"
        return None

    def _decide(self, picks, published, bars, now, priced):
        today = now.date().isoformat()
        picks = [p for p in picks if p["date"] <= today]
        newest = max((p["date"] for p in picks), default="")
        scanned = {p["date"] for p in picks}
        for d in self.scan_days:
            stale = (now.date() - date.fromisoformat(d)).days > 4
            if d not in self.done_scans and d < today and (d < newest or (stale and d != newest)):
                why = "gap: night missed, not backdated" if d in scanned else "gap: no scan logged"
                self.skips.append({"scan": d, "ticker": "*", "reason": why})
                self.done_scans.add(d)
        if newest not in self.scan_days or newest in self.done_scans:
            return
        by_ticker = {}
        for p in picks:
            if p["date"] == newest and normalize(p["call"]) in (BULLISH, BEARISH):
                by_ticker.setdefault(p["ticker"], []).append(p)
        if any((newest, t, p["lens"], p["run_id"]) not in published for t, ps in by_ticker.items() for p in ps):
            return
        if not priced:
            self.skips.append({"scan": newest, "ticker": "*", "reason": "gap: no prices"})
        held = set(self.held_tickers)
        queues, allowed = {v: [] for v in VIEWS}, {}
        for ticker, calls in sorted(by_ticker.items()):
            if len({normalize(p["call"]) for p in calls}) > 1:
                self.skips.append({"scan": newest, "ticker": ticker, "reason": "opposite calls on the same day"})
                continue
            scored = [(strength(p), p) for p in calls if strength(p) is not None]
            if not scored:
                self.skips.append({"scan": newest, "ticker": ticker, "reason": "no stored score or confidence"})
                continue
            side = "long" if normalize(calls[0]["call"]) == BULLISH else "short"
            said = max(published[(newest, ticker, p["lens"], p["run_id"])] for p in calls)
            d = entry_day(ticker, said)
            refused = self._short_refusal(ticker, side, bars, today)
            if ticker in held:
                self.skips.append({"scan": newest, "ticker": ticker, "reason": "already held"})
            elif d is None:
                self.skips.append({"scan": newest, "ticker": ticker,
                                   "reason": f"no calendar for {calendars.name(calendars.suffix(ticker))}"})
            elif not self.entries[0] <= d <= self.entries[1]:
                self.skips.append({"scan": newest, "ticker": ticker,
                                   "reason": f"entry {d} is outside the days of entries, {self.entries[0]} to {self.entries[1]}"})
            elif not priced and side == "short" and not calendars.suffix(ticker):
                self.skips.append({"scan": newest, "ticker": ticker,
                                   "reason": "no prices: the short limits could not be measured"})
            elif refused:
                self.skips.append({"scan": newest, "ticker": ticker, "reason": refused})
            else:
                allowed[ticker] = (side, said, d)
                for s, p in scored:
                    view = p["lens"] or "mispricing"
                    queues[view].append((-s, tie(newest, ticker, view), ticker, p))
        for q in queues.values():
            q.sort(key=lambda c: c[:3], reverse=True)
        taken = []
        while len(taken) < RULES["max_new_per_day"] and any(queues.values()):
            for view in VIEWS:
                q = queues[view]
                while q and q[-1][2] in taken:
                    q.pop()
                if not q or len(taken) >= RULES["max_new_per_day"]:
                    continue
                neg, _, ticker, call = q.pop()
                taken.append(ticker)
                side, said, d = allowed[ticker]
                if open_utc(calendars.suffix(ticker), date.fromisoformat(d)) <= now:
                    self.skips.append({"scan": newest, "ticker": ticker,
                                       "reason": "missed: the entry open had passed when the night ran, not backdated"})
                    continue
                self.pending.append({
                    "ticker": ticker, "scan": newest, "entry_session": d, "rank": len(taken),
                    "strength": -neg, "side": side, "lens": view, "run_id": call["run_id"],
                    "published_at": said.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                })
        for ticker in allowed:
            if ticker not in taken:
                self.skips.append({"scan": newest, "ticker": ticker,
                                   "reason": f"not among the day's {RULES['max_new_per_day']} picks"})
        if not by_ticker:
            self.skips.append({"scan": newest, "ticker": "*", "reason": "no directional call in the scan"})
        if newest in self.scan_days:
            self.done_scans.add(newest)
