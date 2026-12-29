"""Test one simple rule on past daily prices.

    python -m scanner.backtest.run --rule above-200-day-average --names FILE --from 2010-01-04 --to 2026-12-22 --bars FILE

Writes the idea to the trial log, then runs, then saves a JSON file and a plain report. The final period
(from config.FINAL_START) stays locked unless --open-final is given. It opens once per rule and every opening counts.
Research and education only: a verdict describes past data and is not advice.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import date, datetime, timedelta, timezone
from functools import partial
from pathlib import Path

from scanner.backtest import bars as btbars, baselines, checks, config, engine, metrics, rules, sessions, source, trials
from scanner.paper import costs, pins

VERDICTS = ("no evidence", "weak evidence", "passed every test here")
SURVIVORSHIP = ("Survivorship bias: the names were picked from a list made today or by someone who knows today. "
                "Companies that failed or were taken over in between are missing, so every line here, the rule's and "
                "the baselines', is likely too good. The past list of names is not in this data.")
LIMITS = ("What the checks miss: they catch a rule that uses later bars it was handed. They cannot see data a rule gets from "
          "anywhere else, so a person has to read the rule before a result counts.")
SMALL_EDGES = ("This tester can miss a small real edge. Measured on made-up bars by scripts/backtest_power.py (5 unrelated names, "
               "16 years, 100 tries for each size, final period opened): an edge of 0.10% a day passed every test 93 of 100 times, "
               "0.07% 41 of 100 and 0.05% 3 of 100, each as the first idea in its log; later ideas face a higher bar. So \"no "
               "evidence\" does not show that there is no edge.")
CODE = ("scanner/calllog.py", "scanner/paper/config.py", "scanner/paper/costs.py", "scanner/paper/nyse_calendar.py")


def code_sha256() -> str:
    files = sorted((config.ROOT / "scanner" / "backtest").glob("*.py")) + [config.ROOT / f for f in CODE]
    return hashlib.sha256("".join(f"{f.name} {pins.file_sha256(f)}\n" for f in files).encode()).hexdigest()


def _periods(start: str, end: str, open_final: bool) -> dict:
    day_before = (date.fromisoformat(config.FINAL_START) - timedelta(days=1)).isoformat()
    out = {"build": sessions.between(start, min(end, day_before))}
    if open_final:
        out["final"] = sessions.between(max(start, config.FINAL_START), end)
    for name, days in out.items():
        if len(days) < config.MIN_PERIOD_SESSIONS:
            raise ValueError(f"the {name} period from {start} to {end} has {len(days)} sessions, "
                             f"at least {config.MIN_PERIOD_SESSIONS} are needed (the final period starts "
                             f"{config.FINAL_START})")
    return out


def _evaluate(bars, names, days, rule, delisted) -> tuple[dict, list]:
    """The rule and its baselines over one period, each starting from the same cash."""
    decisions = engine.decide(bars, names, days, rule.decide)
    checks.no_look_ahead(bars, names, days, rule.decide, decisions)
    checks.no_price_level(bars, names, days, rule.decide, decisions)
    market = engine.Market(bars, names, days, delisted)
    done = engine.execute(market, decisions)
    mine = metrics.summary(done)
    twice = {"rule": engine.execute(market, decisions, cost_multiple=2),
             "spy": baselines.hold_all(bars, [config.BENCHMARK], days, cost_multiple=2),
             "equal_weight": baselines.hold_all(bars, names, days, cost_multiple=2, delisted=delisted)}
    short = {k: metrics.summary(r) for k, r in twice.items()}
    return {"from": days[0], "to": days[-1], "sessions": len(days), "rule": mine,
            "spy": metrics.summary(baselines.hold_all(bars, [config.BENCHMARK], days)),
            "equal_weight": metrics.summary(baselines.hold_all(bars, names, days, delisted=delisted)),
            "double_cost": {k: {"sharpe": m["sharpe"], "yearly_return": m["yearly_return"]} for k, m in short.items()},
            "random": baselines.against_random(market, decisions, mine["sharpe"])}, done.trades


def _behind(period) -> list[str]:
    out = []
    for costs_label, side in (("", period), (" at twice the cost", period["double_cost"])):
        mine = side["rule"]["sharpe"]
        for key, label in (("spy", "SPY held throughout"), ("equal_weight", "the same names held throughout")):
            other = side[key]["sharpe"]
            if mine is None or (other is not None and mine <= other):
                out.append(f"its Sharpe ratio is not above {label}{costs_label}")
    return out


def allowance(looks: int) -> float:
    """What this look may spend of the 5 percent allowance for luck. 1/(k(k+1)) summed over every k is 1, so all
    looks together, past and future, never spend more than the 5 percent."""
    return config.ALPHA / (looks * (looks + 1))


def _few(period) -> list[str]:
    n, days = period["rule"]["round_trips"], period["rule"]["exit_days"]
    if n < config.MIN_ROUND_TRIPS:
        return [f"only {n} finished trades, {config.MIN_ROUND_TRIPS} are needed"]
    if days < config.MIN_ROUND_TRIPS:
        return [f"only {days} day(s) with a finished trade, {config.MIN_ROUND_TRIPS} are needed (names that leave on the "
                "same day are one decision)"]
    return []


def _luck(period, looks: int) -> list[str]:
    chance, limit = period["random"]["chance"], allowance(looks)
    if chance <= limit:
        return []
    more = "" if 1 / (1 + period["random"]["count"]) <= limit else " (more random rules are needed for this many looks)"
    return [f"random rules do as well {chance:.1%} of the time, the limit after {looks} look(s) is {limit:.3%}{more}"]


def judge(result: dict, runs: int, deflated, opened: int) -> tuple[str, list[str]]:
    build, final = result["build"], result["final"]
    why = _behind(build) + _luck(build, runs) + _few(build)
    if deflated is None or deflated < 1 - config.ALPHA:
        why.append("its deflated Sharpe ratio is below 0.95")
    if why:
        return VERDICTS[0], ["Build period: " + w for w in why]
    if final is None:
        return VERDICTS[1], ["It passed every build test. The final period is still locked."]
    why = _behind(final)
    if why:
        return VERDICTS[0], ["It passed the build period and failed the final period: " + w for w in why]
    why = _luck(final, opened) + _few(final)
    if why:
        return VERDICTS[1], ["Final period: " + w for w in why]
    return VERDICTS[2], ["It passed every test in both periods. That describes the past and says nothing certain "
                         "about what comes next."]


def _cannot_pass(result, runs: int, opened: int):
    """Said before the verdict when even the best result there is could not get under the limit."""
    short = [f"the {key} period after {looks} look(s)" for key, looks in (("build", runs), ("final", opened))
             if result[key] and 1 / (1 + result[key]["random"]["count"]) > allowance(looks)]
    if not short:
        return None
    return ("This run cannot pass, whatever the rule: raise RANDOM_COUNT. This says nothing about the idea. "
            f"Too few random rules for {' and '.join(short)}.")


def _too_good(result) -> list[str]:
    """A flag, not a verdict: daily rules this good are nearly always reading the future."""
    return [f"{key.capitalize()} period: a yearly Sharpe ratio of {period['rule']['sharpe']:.1f} is too good to be true, look for a mistake"
            for key, period in sorted(result.items()) if period and (period["rule"]["sharpe"] or 0) > config.SHARPE_TOO_GOOD]


def _count(rows, build_rule) -> dict:
    """How many ideas were tried and what that does to the Sharpe ratio. Every run counts as an idea,
    repeats and failures too, which can only make the bar higher."""
    ideas = trials.ideas(rows)
    s = build_rule["sharpe_parts"]
    sharpes = trials.build_sharpes(rows) + ([s["daily"]] if s["daily"] is not None else [])
    # With few or repeated trials the spread between them is near zero, which would switch the correction
    # off. So the spread is never taken below what pure noise gives a Sharpe estimate, 1/(T-1).
    var = 1 / (s["n"] - 1)
    if len(sharpes) > 1:
        mean = sum(sharpes) / len(sharpes)
        var = max(var, sum((x - mean) ** 2 for x in sharpes) / (len(sharpes) - 1))
    luck = metrics.expected_max_sharpe(len(ideas), var)
    known = s["daily"] is not None
    return {"runs": len(ideas),
            "different_ideas": len({json.dumps([i["rule"], i["params"], i["names"], i["from"], i["to"]]) for i in ideas}),
            "failed_or_unfinished": len(ideas) - 1 - sum(r["event"] == "RESULT" for r in rows),
            "luck_sharpe": luck * config.YEAR ** 0.5,
            "deflated_sharpe": metrics.psr(s["daily"], luck, s["n"], s["skew"], s["kurtosis"]) if known else None}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def backtest(rule, names, start, end, *, load, log_path, open_final=False, now=None, real_jumps=frozenset(), delisted=None) -> dict:
    """One run, from the written idea to the logged result. ``now`` fixes every timestamp, for tests."""
    names, delisted = list(dict.fromkeys(names)), delisted or {}
    if not names:
        raise ValueError("the list of names is empty")
    if set(delisted) - set(names):
        raise ValueError(f"stated as delisted but not on the list of names: {', '.join(sorted(set(delisted) - set(names)))}")
    periods = _periods(start, end, open_final)
    earlier = trials.read(log_path)
    if open_final:
        trials.refuse_second_look(earlier, rule.name, trials.rule_key(rule.decide))
    trial = trials.open_idea(log_path, rule.name, now or utc_now(), {
        "rule": rule.name, "idea": rule.idea, "why": rule.why, "kill": rule.kill, "params": rule.params,
        "names": names, "from": start, "to": end, "open_final": open_final, "code_sha256": code_sha256(),
        "real_jumps": sorted(f"{t}:{d}" for t, d in real_jumps), "delisted": delisted})
    try:
        out = _run(rule, names, start, end, periods, trial, load, log_path, now, real_jumps, delisted)
    except BaseException as exc:
        trials.add(log_path, trial, "FAILED", rule.name, now or utc_now(), {"error": f"{type(exc).__name__}: {exc}"[:500]})
        raise
    r = out["result"]
    trials.add(log_path, trial, "RESULT", rule.name, now or utc_now(), {
        "data_sha256": out["data"]["sha256"], "result_sha256": out["result_sha256"], "verdict": out["verdict"],
        "build_sharpe_daily": r["build"]["rule"]["sharpe_parts"]["daily"],
        "final_sharpe_daily": r["final"] and r["final"]["rule"]["sharpe_parts"]["daily"]})
    shown, usual = Path(log_path).resolve(), (config.ROOT / config.LOG_PATH).resolve()
    inside = shown.is_relative_to(config.ROOT.resolve())
    out["log"] = {"path": str(shown.relative_to(config.ROOT.resolve()) if inside else log_path),
                  "default": shown == usual, "rows": len(trials.read(log_path)), "head": trials.head(log_path), "new": not trials.ideas(earlier)}
    return out


def _run(rule, names, start, end, periods, trial, load, log_path, now, real_jumps, delisted) -> dict:
    # Refused before any bars are loaded: an opening cannot be taken back, and this one could not pass.
    if "final" in periods and 1 / (1 + config.RANDOM_COUNT) > allowance(len(trials.ideas(trials.read(log_path)))):
        raise ValueError("Not opened: this run cannot pass, whatever the rule. Raise RANDOM_COUNT first. "
                         "The final period is still unused.")
    last = list(periods.values())[-1][-1]
    delisted = {t: v for t, v in delisted.items() if v[0] <= last}  # a later one would tell of the locked period
    warm = max(date.fromisoformat(start) - timedelta(days=config.WARMUP_DAYS), sessions.FIRST).isoformat()
    # Locked days are cut off here, before a check, a hash or a rule can touch them.
    loaded, note = load(sorted({config.BENCHMARK, *names}), end)
    used = btbars.cut(loaded, warm, last)
    gone = [t for t in (config.BENCHMARK, *names) if t not in used]
    if gone:
        raise btbars.DataError(f"no bars up to {last} for {', '.join(gone)}")
    quality = btbars.check(used, last, real_jumps, delisted)
    if quality[config.BENCHMARK]["first"] > periods["build"][0]:
        raise btbars.DataError(f"{config.BENCHMARK} has no bars before {quality[config.BENCHMARK]['first']}")
    if "final" in periods:
        trials.add(log_path, trial, "FINAL_OPEN", rule.name, now or utc_now(),
                   {"from": periods["final"][0], "to": last, "rule_key": trials.rule_key(rule.decide)})
    frozen = engine.freeze(used)
    result, trades = {"final": None}, {}
    for key, days in periods.items():
        result[key], trades[key] = _evaluate(frozen, names, days, rule, delisted)
    rows = trials.read(log_path)
    count, opened = _count(rows, result["build"]["rule"]), trials.times_opened(rows)
    verdict, reasons = judge(result, count["runs"], count["deflated_sharpe"], opened)
    return {
        "trial": trial, "cannot_pass": _cannot_pass(result, count["runs"], opened), "verdict": verdict, "reasons": _too_good(result) + reasons,
        "rule": {"name": rule.name, "idea": rule.idea, "why": rule.why, "kill": rule.kill, "params": rule.params},
        "names": names, "from": start, "to": end,
        "data": {"source": note, "sha256": btbars.sha256(used), "first_bar_used": min(q["first"] for q in quality.values()),
                 "last_bar_used": last, "names": quality, "real_jumps": sorted(f"{t}:{d}" for t, d in real_jumps),
                 "delisted": {t: list(v) for t, v in delisted.items()},
                 "prices": "taken as already adjusted for splits and dividends"},
        "survivorship": SURVIVORSHIP,
        "cost_bps_per_side": costs.cost_bps(None, None),
        "final_period": {"starts": config.FINAL_START, "opened_now": "final" in periods, "times_opened": opened},
        "trials": count, "result": result,
        "result_sha256": hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest(),
        "trades": trades,
    }


# ---- plain report ------------------------------------------------------------------
def _pct(x, digits=1):
    return "n/a" if x is None else f"{x * 100:.{digits}f}%"


def _num(x):
    return "n/a" if x is None else f"{x:.2f}"


def _table(period) -> list[str]:
    cols = [period["rule"], period["spy"], period["equal_weight"]]
    line = lambda label, f: f"  {label:<30}" + "".join(f"{f(c):>16}" for c in cols)  # noqa: E731
    r = period["random"]
    out = [
        f"  {'':<30}{'rule':>16}{'SPY held':>16}{'names held':>16}",
        line("Total return", lambda c: _pct(c["total_return"])),
        line("Return per year", lambda c: _pct(c["yearly_return"])),
        line("Volatility per year", lambda c: _pct(c["volatility"])),
        line("Worst drawdown (at closes)", lambda c: _pct(c["worst_drawdown"])),
        line("Sharpe ratio (cash rate 0)", lambda c: _num(c["sharpe"])),
        line("  95% range", lambda c: f"{_num(c['sharpe_low'])} to {_num(c['sharpe_high'])}"),
        line("Turnover per year", lambda c: _pct(c["turnover"], 0)),
        line("Costs paid", lambda c: f"${c['costs_paid']:,.0f}"),
        line("Trades (each side counts)", lambda c: f"{c['trades']:,}"),
        line("Days with any holding", lambda c: _pct(c["days_in_market"])),
        line("Average share invested", lambda c: _pct(c["average_invested"])),
    ]
    twice = [period["double_cost"][k] for k in ("rule", "spy", "equal_weight")]
    out.append(f"  {'Sharpe ratio at twice the cost':<30}" + "".join(f"{_num(c['sharpe']):>16}" for c in twice))
    out += [line(f"  {y}", lambda c, y=y: _pct(c["by_year"][y])) for y in period["rule"]["by_year"]]
    out.append(f"  Against {r['count']:,} random rules that trade about as often: its Sharpe ratio is above {_pct(r['share_beaten'])} "
               f"of them (5th, middle, 95th: {_num(r['sharpe_5th'])}, {_num(r['sharpe_middle'])}, {_num(r['sharpe_95th'])}).")
    return out


def report(out: dict) -> str:
    t, f, d, res = out["trials"], out["final_period"], out["data"], out["result"]
    gaps = {n: q["missing"] for n, q in d["names"].items() if q["missing"]}
    late = [f"{n} ({q['first']})" for n, q in d["names"].items() if q["first"] > res["build"]["from"]]
    lines = [
        f"Backtest {out['trial']}: {out['rule']['name']}",
        f"Data source: {d['source']}",
        "Research and education only. This describes the past and is not advice.", "",
        *([out["cannot_pass"], ""] if out["cannot_pass"] else []),
        f"Verdict: {out['verdict']}", *(f"  - {r}" for r in out["reasons"]), "",
        SMALL_EDGES, LIMITS, "",
        f"Idea, written before the run: {out['rule']['idea']}",
        f"Names: {', '.join(out['names'])}",
        out["survivorship"], "",
        f"Build period, {res['build']['from']} to {res['build']['to']}, {res['build']['sessions']:,} sessions", *_table(res["build"]), "",
    ]
    if res["final"]:
        lines += [f"Final period, {res['final']['from']} to {res['final']['to']}, {res['final']['sessions']:,} sessions", *_table(res["final"])]
    else:
        lines.append(f"Final period, from {f['starts']}: LOCKED, not looked at in this run.")
    lines += [
        f"The final period has been opened {f['times_opened']} time(s) in this log, all ideas together.",
        "A rule that was edited and given a new name counts as a new idea here, so it can open the final period again.", "",
        f"Ideas tried: {t['runs']} run(s), {t['different_ideas']} different, {t['failed_or_unfinished']} failed or unfinished. All of them count.",
        f"Best yearly Sharpe ratio luck alone would give after that many: {_num(t['luck_sharpe'])}",
        f"Deflated Sharpe ratio (build): {_num(t['deflated_sharpe'])}. A confidence level that the true Sharpe ratio is above that luck level, not the chance of it.",
        "  It asks about zero skill, not about beating SPY; the baselines above do that.", "",
        f"How it trades: decide after the close, fill at the next open, {out['cost_bps_per_side']:g} basis points per side, one equal slot per",
        "  name, no borrowing, idle cash earns nothing. Baselines use the same engine, days and costs.",
        "  Many names leaving on one day count as that many finished trades, though it was one decision.",
        f"  So a verdict also needs {config.MIN_ROUND_TRIPS} different days with a finished trade in each period.",
        f"Data: {d['first_bar_used']} to {d['last_bar_used']}, prices {d['prices']}.",
        f"  Missing days, not filled in: {'; '.join(f'{n} {len(v)} ({v[0]})' for n, v in gaps.items()) or 'none'}.",
        f"  Names that start after the period does: {', '.join(late) or 'none'}.",
        *([f"  Large overnight moves confirmed as real: {', '.join(d['real_jumps'])}."] if d["real_jumps"] else []),
        *(f"  {t} left on {day} at ${price:g} a share, as stated for this run." for t, (day, price) in d["delisted"].items()),
        f"  Data hash {d['sha256']}",
        f"Trial log: {out['log']['path']}, {out['log']['rows']} rows, head {out['log']['head']}",
        *([] if out["log"]["default"] else [f"WARNING: This is not the default trial log ({config.LOG_PATH}). Ideas tried and "
                                            "final periods opened in any other log are not counted here."]),
        *(["WARNING: This trial log is new. Ideas tried and final periods opened in any other log are not counted here."]
          if out["log"]["new"] else []),
    ]
    return "\n".join(lines) + "\n"


# ---- command line --------------------------------------------------------------------
def read_names(path) -> list[str]:
    rows = (line.split("#")[0].strip() for line in Path(path).read_text(encoding="utf-8").splitlines())
    return list(dict.fromkeys(r.upper() for r in rows if r))


def _jump(text):
    ticker, _, day = text.rpartition(":")
    if not ticker:
        raise argparse.ArgumentTypeError("use TICKER:YYYY-MM-DD")
    return ticker.upper(), date.fromisoformat(day).isoformat()


def _delisted(text):
    left, _, price = text.rpartition(":")
    ticker, day = _jump(left)
    return ticker, (day, float(price))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m scanner.backtest.run", description=__doc__.split("\n")[0])
    iso = lambda s: date.fromisoformat(s).isoformat()  # noqa: E731
    ap.add_argument("--rule", required=True, choices=sorted(rules.RULES))
    ap.add_argument("--names", required=True, help="text file, one ticker per line, # starts a comment")
    ap.add_argument("--from", dest="start", required=True, type=iso)
    ap.add_argument("--to", dest="end", required=True, type=iso)
    where = ap.add_mutually_exclusive_group()
    where.add_argument("--bars", help="bars JSON file, adjusted for splits and dividends (default: the local cache)")
    where.add_argument("--yahoo", action="store_true", help="allow a Yahoo download when the cache has no bars; read "
                       "the note on its terms in scanner/backtest/source.py first")
    ap.add_argument("--open-final", action="store_true", help="open the locked final period; logged and counted for good")
    ap.add_argument("--real-jump", action="append", type=_jump, default=[], metavar="TICKER:DATE",
                    help="confirm that a very large overnight move was real and not a split")
    ap.add_argument("--delisted", action="append", type=_delisted, default=[], metavar="TICKER:DATE:PRICE",
                    help="a name that left the exchange: the first session without it, and the dollars a share its holders "
                         "got, adjusted like the bars. Keeps failed companies in the test")
    ap.add_argument("--log", default=str(config.ROOT / config.LOG_PATH))
    ap.add_argument("--out", default=str(config.ROOT / config.OUT_DIR))
    a = ap.parse_args(argv)
    try:
        out = backtest(rules.RULES[a.rule], read_names(a.names), a.start, a.end, log_path=a.log,
                       load=partial(source.load, path=a.bars, yahoo=a.yahoo), open_final=a.open_final, real_jumps=frozenset(a.real_jump),
                       delisted=dict(a.delisted))
    except (ValueError, OSError, checks.LookAheadError, checks.PriceLevelError) as exc:
        print(f"no result: {exc}", file=sys.stderr)
        return 1
    text = report(out)
    base = Path(a.out) / f"{out['trial']}-{a.rule}"
    base.parent.mkdir(parents=True, exist_ok=True)
    base.with_suffix(".json").write_text(json.dumps(out, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    base.with_suffix(".txt").write_text(text, encoding="utf-8")
    print(text)
    print(f"Saved {base}.json and .txt")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
