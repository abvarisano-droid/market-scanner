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
import io
import json
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from scanner import calendars
from scanner.labels import BEARISH, BULLISH, normalize
from scanner.paper import bars_fetch, bars_stats, config, costs, journal, nyse_calendar, pins

RULES_PATH = config.ROOT / "data/paper/rules/v2.0.json"
RULES = json.loads(RULES_PATH.read_text(encoding="utf-8"))
JOURNAL_PATH = config.ROOT / "data/paper/book/journal.csv"
REBUILT_DIR = config.ROOT / "data/paper/book/rebuilt"
ARM = "book"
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
              "notional", "pnl", "cost_bps", "reason"]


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


def _bar_or_void(pos, bars, d, today):
    """(bar, None), or (None, void reason), or (None, None) while the bar can still arrive."""
    held = bars.get(pos["ticker"], [])
    for b in held:
        if b[0] == d:
            if min(b[1:5]) > 0:
                return b, None
            return None, f"no bar usable on {d}: a price is not above zero"
    sfx = calendars.suffix(pos["ticker"])
    later = sum(1 for x in _sessions_from(sfx, date.fromisoformat(d)) if d < x.isoformat() < today)
    if later > RULES["max_hold_sessions"] or (held and held[-1][0] > d):
        return None, f"no bar for {d}"
    return None, None


def _walk(pos, bars, today):
    """The exit payload, a void reason (str), or None while the position is still open."""
    sfx = calendars.suffix(pos["ticker"])
    sign = 1 if pos["side"] == "long" else -1
    stop, target = pos["stop"], pos["target"]
    held = 0
    for d in _sessions_from(sfx, date.fromisoformat(pos["entry_session"])):
        d, held = d.isoformat(), held + 1
        if d >= today:
            return None
        bar, void = _bar_or_void(pos, bars, d, today)
        if bar is None:
            return void
        o, h, low, c = bar[1:5]
        worst, best = (low, h) if sign > 0 else (h, low)
        price = why = None
        if held > 1 and (o - stop) * sign <= 0:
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
                    "reason": why, "return": round(ret, 8), "pnl": round(pos["notional"] * ret, 6)}
    return f"the {calendars.name(sfx)} calendar ends before the hold does"


def settle(rows, published, bars, now):
    """FILL, EXIT and VOID rows for everything that can be resolved from bars dated before today."""
    today = now.date().isoformat()
    every = positions(rows)
    filled = [p for p in every if p.get("FILL") and not p.get("VOID")]
    out = []

    def close(pos):
        result = _walk(pos, bars, today)
        if isinstance(result, str):
            out.append(_row(now, pos["ticker"], "VOID", {"entry_session": pos["entry_session"], "reason": result}))
            pos["VOID"] = True
            filled.remove(pos)
        elif result:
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
        bar, reason = _bar_or_void(pos, bars, d, today)
        if bar is None:
            if reason:
                void(reason.replace("no bar for", "no bar on the entry session"))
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


def decide(rows, picks, published, now, sessions):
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
    ranked = []
    for ticker, calls in by_ticker.items():
        if len({normalize(p["call"]) for p in calls}) > 1:
            skip(newest, ticker, "opposite calls on the same day")
            continue
        scored = [(strength(p), p) for p in calls if strength(p) is not None]
        if not scored:
            skip(newest, ticker, "no stored score or confidence")
            continue
        best, call = max(scored, key=lambda s: s[0])
        said = max(published[(newest, ticker, p["lens"], p["run_id"])] for p in calls)
        ranked.append((-best, ticker, call, said))
    taken = 0
    for neg, ticker, call, said in sorted(ranked, key=lambda r: r[:2]):
        d = entry_session(ticker, said)
        if ticker in held:
            skip(newest, ticker, "already held")
        elif d is None:
            skip(newest, ticker, f"no calendar for {calendars.name(calendars.suffix(ticker))}")
        elif taken >= RULES["max_new_per_day"]:
            skip(newest, ticker, f"not among the day's {RULES['max_new_per_day']} strongest")
        elif _open_utc(calendars.suffix(ticker), date.fromisoformat(d)) <= now:
            skip(newest, ticker, "missed: the entry open had passed when the night ran, not backdated")
        else:
            taken += 1
            out.append(_row(now, ticker, "DECISION", {
                "scan": newest, "entry_session": d, "rank": taken, "strength": -neg,
                "side": "long" if normalize(call["call"]) == BULLISH else "short",
                "lens": call["lens"], "run_id": call["run_id"], "published_at": _stamp(said)}))
    if not by_ticker:
        skip(newest, "*", "no directional call in the scan")
    return out


def night(rows, picks, published, bars, now, sessions):
    """The new rows of one night. Exits are settled first, so a ticker that left can be decided again."""
    today = now.date().isoformat()
    seen = {t: [b for b in v if b[0] < today] for t, v in bars.items()}
    new = settle(rows, published, seen, now)
    return new + decide(rows + new, picks, published, now, sessions)


def nightly(path, picks, published, fetch, now):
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
    need = sorted({p["ticker"] for p in positions(rows) if not (p.get("EXIT") or p.get("VOID"))})
    bars = fetch(need) if need else {}
    new += night(rows + new, picks, published, bars, now, genesis["sessions"])
    journal.append(path, new)
    return new


def _write_bars(path, bars):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["ticker", "date", "open", "high", "low", "close"])
    for t in sorted(bars):
        w.writerows([t, *b[:5]] for b in bars[t])
    path.write_bytes(gzip.compress(buf.getvalue().encode(), 9, mtime=0))


def read_bars(path):
    out = {}
    rd = csv.reader(io.StringIO(gzip.decompress(path.read_bytes()).decode()))
    next(rd)
    for t, d, *prices in rd:
        out.setdefault(t, []).append((d, *map(float, prices)))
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
    if fetch is None:
        bars = read_bars(out_dir / "bars.csv.gz")
    else:
        got = fetch(sorted({p["ticker"] for p in window} | {"SPY"}))
        bars = {t: [(b[0], *(round(float(x), 6) for x in b[1:5])) for b in v if first <= b[0] < now.date().isoformat()]
                for t, v in got.items()}
    rows = []
    for d in sorted({p["date"] for p in window}):
        said = [published[k] for p in window if p["date"] == d
                for k in [(d, p["ticker"], p["lens"], p["run_id"])] if k in published]
        if said:
            rows += night(rows, [p for p in window if p["date"] <= d], published, bars, max(said), days)
    rows += night(rows, [], published, bars, now, days)

    mark = f"rebuilt afterwards on {now.date().isoformat()}, from calls published at the time"
    every = positions(rows)
    filled = [p for p in every if p.get("FILL") and not p.get("VOID")]
    table = []
    for p in every:
        status = "no trade" if p.get("VOID") else "closed" if p.get("EXIT") else "open" if p.get("FILL") else "pending"
        table.append(dict(p, status=status))
    table += [{"scan": _pay(r)["scan"], "ticker": r["ticker"], "status": "skipped", "reason": _pay(r)["reason"]}
              for r in rows if r["event"] == "SKIP"]
    out_dir.mkdir(parents=True, exist_ok=True)
    with (out_dir / "trades.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, TRADE_COLS, extrasaction="ignore", lineterminator="\n")
        w.writeheader()
        w.writerows(dict(t, mark=mark, scan_date=t["scan"])
                    for t in sorted(table, key=lambda t: (t["scan"], t["status"] == "skipped", t["ticker"])))
    curve = [equity(filled, bars, d) for d in days]
    peak, worst = RULES["start_equity"], 0.0
    for v in curve:
        peak = max(peak, v)
        worst = min(worst, v / peak - 1)
    start = min((p["entry_session"] for p in filled), default=None)
    spy = [b for b in bars.get("SPY", []) if start and start <= b[0] <= end]
    closed = [p for p in filled if p.get("EXIT")]
    markets = {}
    for p in filled:
        markets[calendars.name(calendars.suffix(p["ticker"]))] = markets.get(
            calendars.name(calendars.suffix(p["ticker"])), 0) + 1
    summary = {
        "mark": mark, "as_of": _stamp(now), "rules_version": RULES["version"], "not_modelled": RULES["not_modelled"],
        "sessions": days, "no_scan": [d for d in days if d not in {p["date"] for p in window}],
        "trades": len(filled), "longs": sum(p["side"] == "long" for p in filled),
        "shorts": sum(p["side"] == "short" for p in filled), "closed": len(closed),
        "open": len(filled) - len(closed), "wins": sum(p["pnl"] > 0 for p in closed), "markets": markets,
        "no_trade": sum(bool(p.get("VOID")) for p in every), "end_equity": round(curve[-1], 2),
        "worst_fall": round(worst, 6), "spy_from": start,
        "spy_return": round(spy[-1][4] / spy[0][1] - 1, 6) if spy else None}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    kept = {p["ticker"] for p in every} | {"SPY"}
    _write_bars(out_dir / "bars.csv.gz", {t: v for t, v in bars.items() if t in kept})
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
        print(json.dumps({k: v for k, v in s.items() if k != "sessions"}))
    else:
        new = nightly(JOURNAL_PATH, picks, published, yahoo_bars, now)
        print(f"paper book: {len(new)} new rows")


if __name__ == "__main__":
    main()
