"""Paper book v2.0: every logged call, any market with a calendar, long and short. Play money, no orders.

Rules: data/paper/rules/v2.0.json. Returns are in the stock's own currency; exchange rates, borrow fees and dividends
are not modelled.

    python -m scanner.paper.book nightly              # the live journal, data/paper/book/journal.csv
    python -m scanner.paper.book rebuild [--offline]  # the last 40 sessions, data/paper/book/rebuilt/

`night` is the one engine for both. It sees only bars dated before the UTC date of its `now`, so a later bar cannot
reach a decision or a fill. The rebuild replays it at each scan's publishing time and never touches the journal.
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import io
import json
import os
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from scanner import calendars
from scanner.labels import BEARISH, BULLISH, normalize
from scanner.paper import bars_fetch, bars_stats, config, costs, journal, nyse_calendar, pins, sim

RULES_PATH = config.ROOT / "data/paper/rules/v2.0.json"
RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))
JOURNAL_PATH = config.ROOT / "data/paper/book/journal.csv"
REBUILT_DIR = config.ROOT / "data/paper/book/rebuilt"
ARM = "book"
VIEWS = ("mispricing", "swing", "short_term")
PAGE_PATH = config.ROOT / "site/data/paper.json"
# Yahoo suffix -> (time zone, regular opening time). The dates come from data/calendars (scanner.calendars).
OPENS = {
    "": ("America/New_York", "09:30"), "TO": ("America/Toronto", "09:30"), "SA": ("America/Sao_Paulo", "10:00"),
    "L": ("Europe/London", "08:00"), "DE": ("Europe/Berlin", "09:00"), "PA": ("Europe/Paris", "09:00"),
    "AS": ("Europe/Amsterdam", "09:00"), "MC": ("Europe/Madrid", "09:00"), "MI": ("Europe/Rome", "09:00"),
    "HE": ("Europe/Helsinki", "10:00"), "T": ("Asia/Tokyo", "09:00"), "HK": ("Asia/Hong_Kong", "09:30"),
    "SS": ("Asia/Shanghai", "09:30"), "NS": ("Asia/Kolkata", "09:15"), "AX": ("Australia/Sydney", "10:00"),
    "KS": ("Asia/Seoul", "09:00"), "KQ": ("Asia/Seoul", "09:00"),
}
TRADE_COLS = ["mark", "status", "scan_date", "ticker", "side", "lens", "strength", "published_at", "entry_session",
              "entry_price", "atr", "stop", "target", "exit_session", "exit_price", "return",
              "notional", "pnl", "cost_bps", "reason", "flag"]


def _utc(text):
    dt = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _stamp(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open_utc(sfx, d):
    zone, hhmm = OPENS[sfx]
    return datetime.combine(d, time.fromisoformat(hhmm), ZoneInfo(zone)).astimezone(timezone.utc)


def _sessions_from(sfx, d):
    """Sessions of the exchange from d on, as far as its calendar file goes."""
    while calendars.covers(sfx, d):
        if calendars.is_session(sfx, d):
            yield d
        d += timedelta(days=1)


def entry_session(ticker, published):
    """The first session of the ticker's exchange that opens after `published`, or None without a calendar."""
    sfx = calendars.suffix(ticker)
    if sfx not in OPENS:
        return None
    for d in _sessions_from(sfx, published.date() - timedelta(days=1)):
        if _open_utc(sfx, d) > published:
            return d.isoformat()
    return None


def strength(p):
    """0 to 100 toward the called side (rules file, "strength"). None when the stored number is missing."""
    mis = p["lens"] in ("", "mispricing")
    raw = p.get("confidence" if mis else "score")
    if raw is None or str(raw) in ("", "nan"):
        return None
    x = float(raw)
    return round(x if mis or normalize(p["call"]) == BULLISH else 100.0 - x, 2)


def _pay(r):
    return json.loads(r["payload"])


def _row(now, ticker, event, payload):
    return {"date": now.date().isoformat(), "ticker": ticker, "event": event, "arm": ARM,
            "session": payload.get("entry_session", payload.get("scan", "")), "decided_at": _stamp(now),
            "payload": json.dumps(payload, sort_keys=True)}


def positions(rows):
    """One dict per DECISION, with its FILL and EXIT or VOID merged in."""
    out = {}
    for r in rows:
        if r["event"] not in ("DECISION", "FILL", "EXIT", "VOID"):
            continue
        p = _pay(r)
        pos = out.setdefault((r["ticker"], p["entry_session"]), {"ticker": r["ticker"]})
        pos.update(p)
        pos[r["event"]] = True
    return list(out.values())


def _ret(pos, price):
    """Net return of the position if it left at `price`, costs on both sides."""
    bps, long = pos["cost_bps"], pos["side"] == "long"
    entry = costs.apply_cost(pos["entry_price"], "buy" if long else "sell", bps)
    out = costs.apply_cost(price, "sell" if long else "buy", bps)
    return (out - entry) / entry if long else (entry - out) / entry


def equity(filled, bars, through):
    """Start money, plus exits up to `through`, plus open positions marked at their last close up to `through`."""
    total = RULES["start_equity"]
    for p in filled:
        if p.get("EXIT") and p["exit_session"] <= through:
            total += p["pnl"]
        elif p["entry_session"] <= through:
            closes = [b[4] for b in bars.get(p["ticker"], []) if p["entry_session"] <= b[0] <= through]
            # the entry cost is paid already; the exit cost is not
            mark = closes[-1] if closes else p["entry_price"]
            entry = costs.apply_cost(p["entry_price"], "buy" if p["side"] == "long" else "sell", p["cost_bps"])
            total += p["notional"] * (mark - entry) / entry * (1 if p["side"] == "long" else -1)
    return total


def _bar_on(bars, ticker, d):
    """The bar of session d with every price above zero, or None."""
    return next((b for b in bars.get(ticker, []) if b[0] == d and min(b[1:5]) > 0), None)


def _no_entry(pos, bars, d, today):
    """Why a trade that never opened is void for lack of its entry bar, or None while the bar can still arrive."""
    held = bars.get(pos["ticker"], [])
    sfx = calendars.suffix(pos["ticker"])
    later = sum(1 for x in _sessions_from(sfx, date.fromisoformat(d)) if d < x.isoformat() < today)
    if later > RULES["max_hold_sessions"] or (held and held[-1][0] >= d):
        return f"no usable bar on the entry session {d}"
    return None


def _walk(pos, bars, today):
    """The exit payload, or None while the position is still open. An opened position is never void."""
    sfx = calendars.suffix(pos["ticker"])
    sign = 1 if pos["side"] == "long" else -1
    stop, target = pos["stop"], pos["target"]
    held = missing = 0
    last, flags = pos["entry_price"], {}
    for d in _sessions_from(sfx, date.fromisoformat(pos["entry_session"])):
        d, held = d.isoformat(), held + 1
        if d >= today:
            return None
        bar = _bar_on(bars, pos["ticker"], d)
        price = why = None
        if bar is None:
            missing += 1
            if missing >= RULES["price_stopped_sessions"]:
                price, why = last, "price stopped"
        else:
            o, h, low, c = bar[1:5]
            if held > 1 and not sim.RATIO_LO <= o / last <= sim.RATIO_HI:
                flags = {"split_suspected": True}
            missing, last = 0, c
            worst, best = (low, h) if sign > 0 else (h, low)
            if held > RULES["max_hold_sessions"]:  # the last session of the hold had no bar: out at the next open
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
            ret = _ret(pos, price)
            return {"entry_session": pos["entry_session"], "exit_session": d, "exit_price": price,
                    "reason": why, "return": round(ret, 8), "pnl": round(pos["notional"] * ret, 6), **flags}
    return None


def settle(rows, published, bars, now):
    """FILL, EXIT and VOID rows for everything that can be resolved from bars dated before today."""
    today = now.date().isoformat()
    every = positions(rows)
    filled = [p for p in every if p.get("FILL") and not p.get("VOID")]
    out = []

    def close(pos):
        result = _walk(pos, bars, today)
        if result:
            out.append(_row(now, pos["ticker"], "EXIT", result))
            pos.update(result, EXIT=True)

    for pos in [p for p in filled if not p.get("EXIT")]:
        close(pos)
    pending = [p for p in every if not (p.get("FILL") or p.get("VOID"))]
    for pos in sorted(pending, key=lambda p: (p["entry_session"], p["rank"])):
        d, ticker = pos["entry_session"], pos["ticker"]

        def void(reason):
            out.append(_row(now, ticker, "VOID", {"entry_session": d, "reason": reason}))

        key = (pos["scan"], ticker, pos["lens"], pos["run_id"])
        said = published.get(key) or _utc(pos["published_at"])
        if said >= _open_utc(calendars.suffix(ticker), date.fromisoformat(d)):
            void(f"published after the planned open ({_stamp(said)})")
            continue
        if d >= today:
            continue
        bar = _bar_on(bars, ticker, d)
        if bar is None:
            reason = _no_entry(pos, bars, d, today)
            if reason:
                void(reason)
            continue
        before = [b for b in bars[ticker] if b[0] < d]
        if before and before[-1][4] > 0 and not sim.RATIO_LO <= bar[1] / before[-1][4] <= sim.RATIO_HI:
            void("split suspected: the open is a split's size away from the last close")
            continue
        day_before = (date.fromisoformat(d) - timedelta(days=1)).isoformat()
        atr = bars_stats.wilder_atr(bars[ticker], RULES["atr_period"], as_of=day_before)
        if not atr:
            void(f"no ATR{RULES['atr_period']}: not enough bars before the entry")
            continue
        money = equity(filled, bars, day_before)
        size = money * RULES["weight"]
        gross = sum(p["notional"] for p in filled
                    if p["entry_session"] <= d and (not p.get("EXIT") or p["exit_session"] >= d))
        if gross + size > money * RULES["gross_cap"] + 1e-6:
            void("gross cap: 100 percent of equity is already invested")
            continue
        price, sign = bar[1], 1 if pos["side"] == "long" else -1
        fill = {"entry_session": d, "entry_price": price, "atr": round(atr, 6), "notional": round(size, 6),
                "cost_bps": costs.cost_bps(None, None),
                "stop": round(price - sign * RULES["stop_atr"] * atr, 6),
                "target": round(price + sign * RULES["target_atr"] * atr, 6)}
        out.append(_row(now, ticker, "FILL", fill))
        pos.update(fill, FILL=True)
        filled.append(pos)
        close(pos)
    return out


def short_refusal(ticker, side, bars, today):
    """Why a short of a US listing is refused, from bars dated before today (so before the entry), or None."""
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


def _tie(scan, ticker, view):
    return hashlib.sha256(f"{scan}|{ticker}|{view}|v{RULES['version']}".encode()).hexdigest()


def decide(rows, picks, published, bars, now, sessions):
    """DECISION and SKIP rows for the newest scan; named gaps for window sessions whose night was missed."""
    today = now.date().isoformat()
    picks = [p for p in picks if p["date"] <= today]
    done = {_pay(r)["scan"] for r in rows if r["event"] in ("DECISION", "SKIP")}
    newest = max((p["date"] for p in picks), default="")
    scanned = {p["date"] for p in picks}
    out = []

    def skip(scan, ticker, reason):
        out.append(_row(now, ticker, "SKIP", {"scan": scan, "reason": reason}))

    for d in sessions:
        stale = (now.date() - date.fromisoformat(d)).days > 4
        if d not in done and d < today and (d < newest or (stale and d != newest)):
            skip(d, "*", "gap: night missed, not backdated" if d in scanned else "gap: no scan logged")
    if newest not in sessions or newest in done:
        return out
    by_ticker = {}
    for p in picks:
        if p["date"] == newest and normalize(p["call"]) in (BULLISH, BEARISH):
            by_ticker.setdefault(p["ticker"], []).append(p)
    if any((newest, t, p["lens"], p["run_id"]) not in published for t, ps in by_ticker.items() for p in ps):
        return out  # not published yet: decide on a later run of the same night
    held = {p["ticker"] for p in positions(rows) if not (p.get("EXIT") or p.get("VOID"))}
    queues, allowed = {v: [] for v in VIEWS}, {}
    for ticker, calls in sorted(by_ticker.items()):
        if len({normalize(p["call"]) for p in calls}) > 1:
            skip(newest, ticker, "opposite calls on the same day")
            continue
        scored = [(strength(p), p) for p in calls if strength(p) is not None]
        if not scored:
            skip(newest, ticker, "no stored score or confidence")
            continue
        side = "long" if normalize(calls[0]["call"]) == BULLISH else "short"
        said = max(published[(newest, ticker, p["lens"], p["run_id"])] for p in calls)
        d = entry_session(ticker, said)
        if ticker in held:
            skip(newest, ticker, "already held")
        elif d is None:
            skip(newest, ticker, f"no calendar for {calendars.name(calendars.suffix(ticker))}")
        elif refused := short_refusal(ticker, side, bars, today):
            skip(newest, ticker, refused)
        else:
            allowed[ticker] = (side, said, d)
            for s, p in scored:
                view = p["lens"] or "mispricing"
                queues[view].append((-s, _tie(newest, ticker, view), ticker, p))
    for q in queues.values():
        q.sort(key=lambda c: c[:3], reverse=True)  # popped from the end: strongest, then lowest hash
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
            if _open_utc(calendars.suffix(ticker), date.fromisoformat(d)) <= now:
                skip(newest, ticker, "missed: the entry open had passed when the night ran, not backdated")
                continue
            out.append(_row(now, ticker, "DECISION", {
                "scan": newest, "entry_session": d, "rank": len(taken), "strength": -neg, "side": side,
                "lens": view, "run_id": call["run_id"], "published_at": _stamp(said)}))
    for ticker in allowed:
        if ticker not in taken:
            skip(newest, ticker, f"not among the day's {RULES['max_new_per_day']} picks")
    if not by_ticker:
        skip(newest, "*", "no directional call in the scan")
    return out


def night(rows, picks, published, bars, now, sessions):
    """The new rows of one night. Exits are settled first, so a ticker that left can be decided again."""
    today = now.date().isoformat()
    seen = {t: [b for b in v if b[0] < today] for t, v in bars.items()}
    new = settle(rows, published, seen, now)
    return new + decide(rows + new, picks, published, seen, now, sessions)


def report(rows, bars, days):
    """What the page and the summary say about a journal: totals, the equity line beside SPY, and the trades."""
    every = positions(rows)
    filled = [p for p in every if p.get("FILL") and not p.get("VOID")]
    skips = [_pay(r) for r in rows if r["event"] == "SKIP"]
    start = min((p["entry_session"] for p in filled), default=None)
    spy = {b[0]: b for b in bars.get("SPY", [])}
    curve, peak, worst, last = [], RULES["start_equity"], 0.0, RULES["start_equity"]
    for d in days:
        value = equity(filled, bars, d)
        peak = max(peak, value)
        worst = min(worst, value / peak - 1)
        if start in spy and d in spy and d >= start:
            last = RULES["start_equity"] * spy[d][4] / spy[start][1]
        curve.append([d, round(value, 2), round(last, 2)])
    trades = {"open": [], "closed": []}
    for p in sorted(filled, key=lambda p: (p["entry_session"], p["ticker"])):
        closed = bool(p.get("EXIT"))
        closes = [b[4] for b in bars.get(p["ticker"], []) if days and p["entry_session"] <= b[0] <= days[-1]]
        now_at = p["exit_price"] if closed else closes[-1] if closes else p["entry_price"]
        trades["closed" if closed else "open"].append({
            "ticker": p["ticker"], "market": calendars.name(calendars.suffix(p["ticker"])), "side": p["side"],
            "view": p["lens"], "entry_day": p["entry_session"], "entry": p["entry_price"],
            "exit_day": p["exit_session"] if closed else None, "exit": now_at,
            "result": p["return"] if closed else round(_ret(p, now_at), 8),
            "reason": p["reason"] if closed else "still open",
            "flag": "split suspected" if p.get("split_suspected") else
                    "price stopped" if p.get("reason") == "price stopped" else ""})
    count = lambda key: {k: sum(key(p) == k for p in filled) for k in sorted({key(p) for p in filled})}  # noqa: E731
    return {"trades": len(filled), "longs": sum(p["side"] == "long" for p in filled),
            "shorts": sum(p["side"] == "short" for p in filled), "wins": sum(t["result"] > 0 for t in trades["closed"]),
            "views": count(lambda p: p["lens"]), "markets": count(lambda p: calendars.name(calendars.suffix(p["ticker"]))),
            "end_equity": curve[-1][1] if curve else RULES["start_equity"], "worst_fall": round(worst, 6),
            "spy_from": start, "spy_return": round(last / RULES["start_equity"] - 1, 6) if start in spy else None,
            "short_refused": sum(s["reason"].startswith("short refused") for s in skips),
            "missed": sum(s["reason"].startswith("missed") for s in skips),
            "no_trade": sum(bool(p.get("VOID")) for p in every),
            "gaps": [{"day": s["scan"], "why": s["reason"][5:]} for s in skips if s["reason"].startswith("gap")],
            "curve": curve, "open": trades["open"], "closed": trades["closed"]}


def _replace(path, text):
    """Write whole or not at all."""
    tmp = path.with_name(path.name + ".tmp")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def write_page(page, journal_path, rebuilt_dir, bars, now):
    """site/data/paper.json: the live part from the journal beside the stored rebuild."""
    rows = journal.read(journal_path)
    today = now.date().isoformat()
    sessions = _pay(rows[0])["sessions"] if rows else nyse_calendar.sessions(
        nyse_calendar.next_session(today), RULES["live_sessions"])
    seen = {t: [b for b in v if b[0] < today] for t, v in bars.items()}
    days = [d for d in sessions if d <= today] if rows else []
    live = dict(report(rows, seen, days), start=sessions[0], of=len(sessions), days_done=len(days))
    stored = rebuilt_dir / "report.json"
    rebuilt = json.loads(stored.read_text(encoding="utf-8")) if stored.exists() else None
    _replace(page, json.dumps({"as_of": _stamp(now), "live": live, "rebuilt": rebuilt},
                              separators=(",", ":")) + "\n")


def nightly(path, picks, published, fetch, now, page=None, rebuilt_dir=REBUILT_DIR):
    """One night on the live journal. The first run writes GENESIS, which fixes the 20 sessions."""
    rows = journal.read(path)
    if rows:
        if not journal.verify_file(path)["ok"]:
            raise journal.JournalError("journal does not verify")
        genesis = _pay(rows[0])
        if genesis["rules_sha256"] != pins.file_sha256(RULES_PATH):
            raise journal.JournalError("data/paper/rules/v2.0.json changed after GENESIS")
        new = []
    else:
        sessions = nyse_calendar.sessions(nyse_calendar.next_session(now.date()), RULES["live_sessions"])
        genesis = {"rules_version": RULES["version"], "rules_sha256": pins.file_sha256(RULES_PATH),
                   "start": sessions[0], "sessions": sessions, "start_equity": RULES["start_equity"]}
        new = [_row(now, "*", "GENESIS", genesis)]
    newest = max((p["date"] for p in picks if p["date"] <= now.date().isoformat()), default="")
    need = {p["ticker"] for p in positions(rows) if not p.get("VOID")}
    if newest in genesis["sessions"]:  # the short limits are measured before the call is taken
        need |= {p["ticker"] for p in picks if p["date"] == newest and normalize(p["call"]) == BEARISH
                 and not calendars.suffix(p["ticker"])}
    bars = fetch(sorted(need | {"SPY"}))
    new += night(rows + new, picks, published, bars, now, genesis["sessions"])
    if new:
        tmp = path.with_name(path.name + ".tmp")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            tmp.write_bytes(path.read_bytes())
        journal.append(tmp, new)
        os.replace(tmp, path)
    if page:
        write_page(page, path, rebuilt_dir, bars, now)
    return new


def _write_bars(path, bars):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ticker", "date", "open", "high", "low", "close", "volume"])
    for t in sorted(bars):
        w.writerows([t, *b] for b in bars[t])
    path.write_bytes(gzip.compress(buf.getvalue().encode(), 9, mtime=0))


def read_bars(path):
    out = {}
    rd = csv.reader(io.StringIO(gzip.decompress(path.read_bytes()).decode()))
    next(rd)
    for t, d, *prices in rd:
        out.setdefault(t, []).append((d, *(float(x) for x in prices if x != "")))
    return out


def rebuild(out_dir, picks, published, fetch, now):
    """The last 40 NYSE sessions before today, replayed. fetch=None repeats from the saved bars, offline."""
    if fetch is None:
        now = _utc(json.loads((out_dir / "summary.json").read_text())["as_of"])
    end = nyse_calendar.sessions((now.date() - timedelta(days=10)).isoformat(), 10)
    end = [d for d in end if d < now.date().isoformat()][-1]
    days = [nyse_calendar.add_sessions(end, -k) for k in range(RULES["rebuild_sessions"] - 1, -1, -1)]
    window = [p for p in picks if days[0] <= p["date"] <= end]
    first = (date.fromisoformat(days[0]) - timedelta(days=60)).isoformat()
    saved = out_dir / "bars.csv.gz"
    bars = read_bars(saved) if saved.exists() else {}
    if fetch is not None:  # only what the saved bars lack: new tickers, and volume for the US short limits
        shorts = {p["ticker"] for p in window if normalize(p["call"]) == BEARISH and not calendars.suffix(p["ticker"])}
        need = sorted(t for t in {p["ticker"] for p in window} | {"SPY"}
                      if t not in bars or (t in shorts and len(bars[t][-1]) < 6))
        for t, v in (fetch(need) if need else {}).items():
            got = {b[0]: (b[0], *(round(float(x), 6) for x in b[1:6]))
                   for b in v if first <= b[0] < now.date().isoformat()}
            if t in bars:  # the saved prices stay; only the volume is added
                bars[t] = [(*b[:5], got[b[0]][5]) if len(got.get(b[0], ())) > 5 else b for b in bars[t]]
            elif got:
                bars[t] = list(got.values())
    rows = []
    for d in sorted({p["date"] for p in window}):
        said = [published[k] for p in window if p["date"] == d
                for k in [(d, p["ticker"], p["lens"], p["run_id"])] if k in published]
        if said:
            rows += night(rows, [p for p in window if p["date"] <= d], published, bars, max(said), days)
    rows += night(rows, [], published, bars, now, days)

    mark = f"rebuilt afterwards on {now.date().isoformat()}, from calls published at the time"
    every = positions(rows)
    table = []
    for p in every:
        status = "no trade" if p.get("VOID") else "closed" if p.get("EXIT") else "open" if p.get("FILL") else "pending"
        flag = "split suspected" if p.get("split_suspected") else ""
        table.append(dict(p, status=status, flag="price stopped" if p.get("reason") == "price stopped" else flag))
    table += [{"scan": _pay(r)["scan"], "ticker": r["ticker"], "status": "skipped", "reason": _pay(r)["reason"]}
              for r in rows if r["event"] == "SKIP"]
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "trades.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, TRADE_COLS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(dict(t, mark=mark, scan_date=t["scan"])
                    for t in sorted(table, key=lambda t: (t["scan"], t["status"] == "skipped", t["ticker"])))
    rep = report(rows, bars, days)
    rep["no_scan"] = [d for d in days if d not in {p["date"] for p in window}]
    rep["from"], rep["to"] = days[0], days[-1]
    _replace(out_dir / "report.json", json.dumps(rep, separators=(",", ":")) + "\n")
    summary = {"mark": mark, "as_of": _stamp(now), "rules_version": RULES["version"],
               "not_modelled": RULES["not_modelled"], "sessions": days,
               **{k: v for k, v in rep.items() if k not in ("curve", "open", "closed", "gaps", "from", "to")},
               "closed": len(rep["closed"]), "open": len(rep["open"])}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    shorts = {p["ticker"] for p in window if normalize(p["call"]) == BEARISH and not calendars.suffix(p["ticker"])}
    kept = {p["ticker"] for p in every} | shorts | {"SPY"}
    _write_bars(saved, {t: v for t, v in bars.items() if t in kept})
    return summary


def load_inputs(root=config.ROOT):
    """(picks, published) from data/picks.csv and data/published.csv, both only read."""
    def rows(name):
        with (root / "data" / name).open(encoding="utf-8", newline="") as f:
            return list(csv.DictReader(f))

    picks = [dict(r, lens=r.get("lens") or "mispricing", run_id=r.get("run_id") or "") for r in rows("picks.csv")]
    published = {(r["date"], r["ticker"], r["lens"] or "mispricing", r["run_id"]): _utc(r["published_at"])
                 for r in rows("published.csv")}
    return picks, published


def yahoo_bars(tickers, period="6mo"):
    """Daily bars as traded (split adjusted, not dividend adjusted), 100 tickers a call."""
    import yfinance as yf

    out = {}
    for i in range(0, len(tickers), 100):
        chunk = tickers[i:i + 100]
        raw = yf.download(chunk, period=period, interval="1d", group_by="ticker", auto_adjust=False,
                          threads=4, progress=False)
        have = set(raw.columns.get_level_values(0))
        out.update(bars_fetch.to_bars({t: raw[t] for t in chunk if t in have}))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("command", choices=["nightly", "rebuild"])
    ap.add_argument("--offline", action="store_true", help="rebuild from the saved bars")
    args = ap.parse_args(argv)
    picks, published = load_inputs()
    now = datetime.now(timezone.utc)
    if args.command == "rebuild":
        s = rebuild(REBUILT_DIR, picks, published, None if args.offline else yahoo_bars, now)
        write_page(PAGE_PATH, JOURNAL_PATH, REBUILT_DIR, {}, now if not args.offline else _utc(s["as_of"]))
        print(json.dumps({k: v for k, v in s.items() if k != "sessions"}))
    else:
        new = nightly(JOURNAL_PATH, picks, published, yahoo_bars, now, page=PAGE_PATH)
        print(f"paper book: {len(new)} new rows")


if __name__ == "__main__":
    main()
