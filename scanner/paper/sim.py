"""Pure paper-trading simulator: fills, exits, VOIDs and equity. No network, no file access.

Bars are {ticker: [(date, open, high, low, close), ...]} with ISO date strings, sorted. A bar may
also carry a sixth field, volume, as the --bars file does; only the first five fields are read.
The session calendar is a list of real NYSE sessions from scanner.paper.nyse_calendar, built with
experiment_sessions(start); the first one is session 1 of the experiment. Holds are counted in
those sessions, never in calendar days, and settle and plan_fills raise ValueError on a list with
a weekend, a holiday or dates out of order.
A VOID refunds the cost basis, so only a split or a halt on the lists `settle` takes can cause one. Any
other crash is a real loss. A split missing from the lists books a false result: an exit after a gap of that
size carries "split_suspected". A stock the feed dropped completely leaves at its entry open, "unpriced".
Every function returns new journal row dicts (scanner.paper.journal.COLS) or numbers; the caller
appends them. Existing rows are never recomputed: a key that already has a row yields nothing.

Order inside one night is settle through the prior session, fills at the open, then settle through
the session itself (its exits and VOIDs, including the entry-day bar of the new fills). Exits
dated the session never fund that session's open fills.
"""
from __future__ import annotations

import json
import math
from datetime import datetime

from scanner.paper import config, costs, nyse_calendar, sizing

RATIO_LO = 0.45
RATIO_HI = 2.2
EPS = 1e-9


def experiment_sessions(start, n=config.SESSIONS):
    """The experiment's n NYSE sessions from the first session on or after start."""
    return nyse_calendar.sessions(start, n)


def _check_sessions(sessions):
    prev = None
    for d in sessions:
        if not nyse_calendar.is_session(d):
            raise ValueError(f"{d} in sessions is not an NYSE session")
        if prev is not None and d <= prev:
            raise ValueError(f"{d} in sessions is not after {prev}; sessions must be strictly ascending")
        prev = d


def _ts(text):
    dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError(f"timestamp {text!r} has no UTC offset; use Z or an offset like -05:00")
    return dt


def _bar_map(bars):
    return {t: {b[0]: b for b in rows} for t, rows in bars.items()}


def _row(date, ticker, event, arm, session, decided_at, payload):
    return {"date": date, "ticker": ticker, "event": event, "arm": arm, "session": session,
            "decided_at": decided_at, "payload": json.dumps(payload, sort_keys=True)}


def _pay(r):
    try:
        return json.loads(r["payload"])
    except (ValueError, TypeError):
        return {}


def _key(r):
    return (r["arm"], r["ticker"], _pay(r).get("entry_session"))


def open_positions(rows, arm=None):
    """FILL payloads (with arm and ticker) that have no EXIT or VOID yet, in fill order."""
    fills, closed = {}, set()
    for r in rows:
        if arm is not None and r["arm"] != arm:
            continue
        if r["event"] == "FILL":
            fills[_key(r)] = dict(_pay(r), arm=r["arm"], ticker=r["ticker"])
        elif r["event"] in ("EXIT", "VOID"):
            closed.add(_key(r))
    return [p for k, p in fills.items() if k not in closed]


def account(rows, bars, start_equity, arm, through, mark_through=None):
    """Replay journal rows dated <= through. Open positions are marked at the last close <= mark_through."""
    mark_through = through if mark_through is None else mark_through
    cash, held = float(start_equity), {}
    for r in rows:
        if r["arm"] != arm or r["date"] > through:
            continue
        p = _pay(r)
        k = _key(r)
        if r["event"] == "FILL":
            cash -= p["shares"] * p["entry_price"]
            held[k] = p
        elif r["event"] == "EXIT" and k in held:
            cash += p["proceeds"]
            del held[k]
        elif r["event"] == "VOID" and k in held:
            cash += p["cost_basis"]
            del held[k]
    bm = _bar_map(bars)
    marks, open_cost = 0.0, 0.0
    for (_, ticker, entry), p in held.items():
        px = p["entry_price"]
        for b in bars.get(ticker, []):
            if entry <= b[0] <= mark_through:
                px = b[4]
        marks += p["shares"] * px
        open_cost += p["shares"] * p["entry_price"]
    return {"cash": cash, "open_cost": open_cost, "marks": marks, "equity": cash + marks}


def equity(rows, bars, start_equity, arm, through):
    """Cash plus open positions marked at the last close on or before `through`."""
    return account(rows, bars, start_equity, arm, through)["equity"]


def _exit_row(pos, d, raw_price, reason, forced, held, flags):
    net = costs.apply_cost(raw_price, "sell", pos["cost_bps"])
    proceeds = pos["shares"] * net
    cost = pos["shares"] * pos["entry_price"]
    return _row(d, pos["ticker"], "EXIT", pos["arm"], d, "", {
        "entry_session": pos["entry_session"], "exit_session": d, "reason": reason,
        "exit_price": raw_price, "net_price": net, "shares": pos["shares"],
        "entry_price": pos["entry_price"], "proceeds": proceeds, "pnl": proceeds - cost,
        "forced_exit": forced, "sessions_held": held, **flags})


def _void_row(pos, d, reason):
    return _row(d, pos["ticker"], "VOID", pos["arm"], d, "", {
        "entry_session": pos["entry_session"], "reason": reason, "flagged": True,
        "shares": pos["shares"], "cost_basis": pos["shares"] * pos["entry_price"]})


def _walk(pos, as_of, bm, sessions, index, splits, halts, max_hold, limit):
    idx0 = index.get(pos["entry_session"])
    if idx0 is None:
        return None
    last = min(idx0 + max_hold - 1, limit - 1)
    forced = idx0 + max_hold - 1 > limit - 1
    tb = bm.get(pos["ticker"], {})
    seen, flags = None, {}  # the last real close so far; marks for the reviewer on the exit row
    for k in range(idx0, len(sessions)):
        d, held = sessions[k], k - idx0 + 1
        if d > as_of:
            return None
        if (pos["ticker"], d) in halts:
            return _void_row(pos, d, "halt")
        if (pos["ticker"], d) in splits:
            return _void_row(pos, d, "split")
        bar = tb.get(d)
        if bar is None:
            if d == as_of:
                return None  # the feed may just be late: retry tomorrow
            if any(d < day <= as_of for day in tb):
                continue  # it trades again later, so this is a gap in the feed
            # No later bar and no confirmed halt: the stock stopped trading, so the position leaves at its last close.
            if seen is not None:
                return _exit_row(pos, d, seen, "no bar", False, held, flags)
            if k < last:
                continue  # the feed no longer knows the stock at all: it has until the end of the hold to come back
            return _exit_row(pos, d, pos["open_price"], "no price", False, held, {**flags, "unpriced": True})
        _, o, h, lo, c = bar[:5]
        if seen and not (RATIO_LO <= o / seen <= RATIO_HI):
            # A gap of any size is a real result: only the splits and halts lists refund the cost basis. This one is
            # also the size of a split, so the exit says that someone should check the lists.
            flags = {"split_suspected": True}
        seen = c
        if k > last:  # the last session of the hold had no bar: out at the first open after it
            return _exit_row(pos, d, o, "forced" if forced else "time", forced, held, flags)
        if k > idx0:
            if o <= pos["stop"]:
                return _exit_row(pos, d, o, "gap_stop", False, held, flags)
            if o >= pos["target"]:
                return _exit_row(pos, d, pos["target"], "gap_target", False, held, flags)
        if lo <= pos["stop"]:
            return _exit_row(pos, d, pos["stop"], "stop", False, held, flags)
        if h >= pos["target"]:
            return _exit_row(pos, d, pos["target"], "target", False, held, flags)
        if k == last:
            return _exit_row(pos, d, c, "forced" if forced else "time", forced, held, flags)
    return None


def settle(arm, as_of, bars, sessions, rows, splits=(), halts=(), max_hold=config.MAX_HOLD,
           limit=config.SESSIONS):
    """EXIT and VOID rows for open positions, walking every bar through `as_of` (catches up)."""
    _check_sessions(sessions)
    bm = _bar_map(bars)
    index = {d: i for i, d in enumerate(sessions)}
    out = []
    for pos in open_positions(rows, arm):
        r = _walk(pos, as_of, bm, sessions, index, set(splits), set(halts), max_hold, limit)
        if r:
            out.append(r)
    return out


def plan_fills(arm, session, open_timestamp, candidates, bars, sessions, rows, start_equity,
               weight=config.WEIGHT, gross_cap=config.GROSS_CAP, max_new=config.MAX_NEW_PER_SESSION,
               limit=config.SESSIONS):
    """FILL or SKIP rows for candidates entering at `session` open. Existing keys yield nothing."""
    _check_sessions(sessions)
    index = {d: i for i, d in enumerate(sessions)}
    seen = {_key(r) for r in rows if r["event"] in ("FILL", "SKIP") and r["arm"] == arm
            and _pay(r).get("entry_session") == session}
    n_new = sum(1 for r in rows if r["event"] == "FILL" and r["arm"] == arm and r["session"] == session)
    prior = sessions[index[session] - 1] if index.get(session, 0) > 0 else ""
    bm = _bar_map(bars)
    out = []

    def skip(c, reason):
        out.append(_row(session, c["ticker"], "SKIP", arm, session, c["decided_at"],
                        {"entry_session": session, "reason": reason}))

    for c in candidates:
        if (arm, c["ticker"], session) in seen:
            continue
        seen.add((arm, c["ticker"], session))
        if session not in index:
            skip(c, "session not in calendar")
            continue
        if index[session] >= limit:
            skip(c, "after session limit")
            continue
        if _ts(c["decided_at"]) >= _ts(open_timestamp):
            skip(c, "decided after open")
            continue
        bar = bm.get(c["ticker"], {}).get(session)
        if bar is None or bar[1] <= 0:
            skip(c, "no bar for entry session")
            continue
        prev = bm.get(c["ticker"], {}).get(prior)
        if prev and prev[4] > 0 and not (RATIO_LO <= bar[1] / prev[4] <= RATIO_HI):
            skip(c, "split suspected")
            continue
        if n_new >= max_new:
            skip(c, "max new per session")
            continue
        bps = costs.cost_bps(c.get("market_cap"), c.get("dollar_adv"))
        entry = costs.apply_cost(bar[1], "buy", bps)
        # EXIT and VOID rows dated `session` happen after the open: they must not fund an open fill.
        at_open = [r for r in rows + out
                   if not (r["event"] in ("EXIT", "VOID") and r["date"] >= session)]
        acct = account(at_open, bars, start_equity, arm, session, mark_through=prior)
        shares = math.floor(sizing.equal_weight_notional(acct["equity"] / config.WEIGHT * weight) / entry)
        if shares < 1:
            skip(c, "shares below one")
            continue
        cost = shares * entry
        if cost > acct["cash"] + EPS:
            skip(c, "insufficient cash")
            continue
        if acct["open_cost"] + cost > gross_cap * acct["equity"] + EPS:
            skip(c, "gross cap")
            continue
        n_new += 1
        out.append(_row(session, c["ticker"], "FILL", arm, session, c["decided_at"], {
            "entry_session": session, "shares": shares, "entry_price": entry, "open_price": bar[1],
            "stop": entry - config.STOP_ATR * c["atr"], "target": entry + config.TARGET_ATR * c["atr"],
            "atr": c["atr"], "cost_bps": bps, "equity_at_fill": acct["equity"],
            "gross_after": acct["open_cost"] + cost, "open_ts": open_timestamp}))
    return out


def advance(arm, session, open_timestamp, candidates, bars, sessions, rows, start_equity,
            splits=(), halts=(), weight=config.WEIGHT, gross_cap=config.GROSS_CAP,
            max_new=config.MAX_NEW_PER_SESSION):
    """One session: settle through it, then take fills. Returns only the new rows."""
    index = {d: i for i, d in enumerate(sessions)}
    prior = sessions[index[session] - 1] if index.get(session, 0) > 0 else ""
    settled = settle(arm, prior, bars, sessions, rows, splits, halts)
    fills = plan_fills(arm, session, open_timestamp, candidates, bars, sessions, rows + settled,
                       start_equity, weight, gross_cap, max_new)
    # Exits dated `session` (old and new positions) are written only after the open fills, so a
    # position that leaves at this session's close still counts in the open's cash and gross.
    session_exits = settle(arm, session, bars, sessions, rows + settled + fills, splits, halts)
    return settled + fills + session_exits
