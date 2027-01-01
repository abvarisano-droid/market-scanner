"""Nightly scan watchdog: which weekdays have no scan by the next day at 12:00 UTC?

Pure logic plus a tiny CLI. No network and no secrets: the CLI reads the repo's own
git log (scan commits are titled "Daily scan YYYY-MM-DD", where the date is the scan's US
market as-of date, not the day the job happened to run) and writes site/data/watchdog.json.

`python -m scanner.watchdog --need-scan` prints need=true|false (also to $GITHUB_OUTPUT): true when
the newest US session that has closed has no scan commit yet. The daily scan workflow uses it as a
gate, so a backup cron or a catch-up dispatch never runs a second scan for the same market date.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from scanner import calendars

ROOT = Path(__file__).resolve().parent.parent
LOOKBACK_DAYS = 10
DEADLINE_HOUR_UTC = 12
NY = ZoneInfo("America/New_York")
CLOSE_NY = (16, 0)  # NYSE regular close, New York time (early closes are treated as full days, a few hours of slack)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def _nth_weekday(y: int, m: int, wd: int, n: int) -> date:
    d = date(y, m, 1)
    d += timedelta(days=(wd - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _last_monday(y: int, m: int) -> date:
    d = date(y, m + 1, 1) - timedelta(days=1) if m < 12 else date(y, 12, 31)
    return d - timedelta(days=d.weekday())


def _observed(d: date) -> date | None:
    """NYSE rule: a Saturday holiday is observed the Friday before, a Sunday holiday the Monday after (New Year on a Saturday is the exception, handled by the caller)."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def us_market_holidays(year: int) -> set[date]:
    out = {
        _nth_weekday(year, 1, 0, 3),            # MLK Day
        _nth_weekday(year, 2, 0, 3),            # Presidents Day
        _easter(year) - timedelta(days=2),      # Good Friday
        _last_monday(year, 5),                  # Memorial Day
        _nth_weekday(year, 9, 0, 1),            # Labor Day
        _nth_weekday(year, 11, 3, 4),           # Thanksgiving
    }
    for d in (date(year, 6, 19), date(year, 7, 4), date(year, 12, 25)):
        out.add(_observed(d))
    ny = date(year, 1, 1)
    if ny.weekday() != 5:  # a Saturday New Year is not observed on Friday Dec 31
        out.add(_observed(ny))
    # Jan 1 of next year falling on Sunday is observed Monday Jan 2 (handled by that year's call)
    return out


def us_early_closes(year: int) -> set[date]:
    """NYSE early closes of that year, from data/calendars/nyse.csv (the only list of them). A year the file does not
    cover has none known."""
    return {d for d in calendars.early_closes("") if d.year == year}


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in us_market_holidays(d.year)


def market_date(now: datetime) -> date:
    """The newest US trading day whose 16:00 New York close has passed at `now` (DST handled by the zone)."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    ny = now.astimezone(NY)
    d = ny.date()
    if (ny.hour, ny.minute) < CLOSE_NY:
        d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def remote_branch_exists(d: date, run=subprocess.run) -> bool:
    """True when origin has the bot branch bot/daily-scan-<d> (its PR is waiting to merge). Any failure
    (no network, git missing, timeout) is False: a failed lookup must never block a scan."""
    try:
        r = run(["git", "ls-remote", "--heads", "origin", f"bot/daily-scan-{d.isoformat()}"],
                cwd=ROOT, capture_output=True, text=True, timeout=30)
    except Exception:
        return False
    return r.returncode == 0 and bool((r.stdout or "").strip())


def scan_branch_state(d: date, run=None) -> str:
    """"pending" when bot/daily-scan-<d> exists and has an open pull request into main, "abandoned" when the branch
    exists without one (a run pushed it, then failed before the pull request was opened), "none" when there is no
    branch. Two failed pull request lookups count as abandoned: a failed lookup must never block a scan. Two scans never
    write at once all the same: the whole daily-scan run is one workflow-level concurrency group, so the gate only
    ever sees a branch whose run has ended, and the next scan replaces it (FORCE=1)."""
    run = run or subprocess.run
    if not remote_branch_exists(d, run=run):
        return "none"
    cmd = ["gh", "pr", "list", "--head", f"bot/daily-scan-{d.isoformat()}", "--base", "main", "--state", "open",
           "--json", "number,isCrossRepository", "--jq", "map(select(.isCrossRepository == false)) | .[0].number // empty"]
    for _ in range(2):
        try:
            r = run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=30)
        except Exception:
            continue
        if r.returncode == 0:
            return "pending" if (r.stdout or "").strip() else "abandoned"
    return "abandoned"


def pending_pull_request(d: date, run=None) -> bool:
    state = scan_branch_state(d, run=run)
    if state == "abandoned":
        print(f"bot/daily-scan-{d.isoformat()} has no open pull request: abandoned, a new scan replaces it", file=sys.stderr)
    return state == "pending"


def need_scan(scan_dates, now: datetime, branch_exists=None) -> bool:
    """True when the newest closed session has no scan commit. With `branch_exists` (a function of the date, the CLI
    passes pending_pull_request), a scan waiting in an open pull request counts as the scan being in, so a second
    scan is not started."""
    md = market_date(now)
    if md in set(scan_dates):
        return False
    return not (branch_exists is not None and branch_exists(md))


def accept_scan(label, asked: date) -> bool:
    """A scan counts only when its label is the session the gate asked for. Dec 2026: runs asked for 12-22, 12-23
    and 12-24 came back labelled with the session before, and went out as repeat scans (pull requests 98, 99, 103, 108)."""
    try:
        return date.fromisoformat(str(label)) == asked
    except ValueError:
        return False


def asked_session(now: datetime) -> date:
    """SCAN_SESSION (the gate's answer, handed to the scan) or else the newest closed session."""
    s = os.environ.get("SCAN_SESSION")
    return date.fromisoformat(s) if s else market_date(now)


def missed_weekdays(scan_dates, now: datetime, lookback_days: int = LOOKBACK_DAYS, since: date | None = None) -> list[date]:
    """Trading weekdays in the last `lookback_days` whose scan is overdue.

    A weekday D is due at 12:00 UTC on D+1 (inclusive). It is missed if due and D is not in scan_dates.
    Weekends and US market holidays are never flagged. Days before `since` (default: the earliest
    scan date) are ignored so a young repo is not blamed for history it never had.
    """
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    have = {d for d in scan_dates}
    start = since or (min(have) if have else None)
    if start is None:
        return []
    out = []
    for back in range(lookback_days, -1, -1):
        d = now.date() - timedelta(days=back)
        if d < start or not is_trading_day(d):
            continue
        due = datetime.combine(d + timedelta(days=1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=DEADLINE_HOUR_UTC)
        if now >= due and d not in have:
            out.append(d)
    return out


def scan_dates_from_git(repo: Path = ROOT) -> list[date]:
    log = subprocess.run(["git", "log", "--format=%s"], cwd=repo, capture_output=True, text=True, check=True).stdout
    return sorted({date.fromisoformat(m) for m in re.findall(r"^Daily scan (\d{4}-\d{2}-\d{2})", log, re.M)})


UNREADABLE = object()  # site/data/arb.json exists but cannot be read as {"as_of": "YYYY-MM-DD"}


def read_arb_as_of(arb_file: Path):
    """as_of from the optional arb file: None when there is no file, UNREADABLE when it is malformed. Never raises."""
    if not arb_file.exists():
        return None
    try:
        as_of = json.loads(arb_file.read_text()).get("as_of")
        date.fromisoformat(as_of)
    except (OSError, ValueError, AttributeError, TypeError):
        return UNREADABLE
    return as_of


def arb_freshness(arb_as_of: str | None, now: datetime) -> dict:
    """Merger arb prices (site/data/arb.json as_of) are stale when they lag the newest closed US session by more than
    one trading day (the refresh runs after the scan, so one session of slack covers a late start)."""
    if arb_as_of is UNREADABLE:
        return {"as_of": None, "stale": True, "unreadable": True}
    prev = market_date(now) - timedelta(days=1)
    while not is_trading_day(prev):
        prev -= timedelta(days=1)
    return {"as_of": arb_as_of, "stale": arb_as_of is None or date.fromisoformat(arb_as_of) < prev}


CALENDAR_WARN_DAYS = 60  # warn this many days before the last date any exchange calendar file covers


def calendar_warnings(today: date) -> list[str]:
    """One sentence per file in data/calendars whose covered range ends within CALENDAR_WARN_DAYS days (or has
    ended). After that date the scanner holds every window of that exchange instead of counting its sessions."""
    out = []
    for stem, (_, last) in sorted(calendars.coverage().items(), key=lambda kv: (kv[1][1], kv[0])):
        left = (last - today).days
        if left <= CALENDAR_WARN_DAYS:
            when = f"ends on {last.isoformat()}, in {left} days" if left >= 0 else f"ended on {last.isoformat()}"
            out.append(f"The {stem} trading calendar (data/calendars/{stem}.csv) {when}. Add the next year's "
                       "dates and extend data/calendars/coverage.json, or its windows will be held.")
    return out


def build_report(scan_dates, now: datetime, arb_as_of: str | None = None, incomplete: dict | None = None) -> dict:
    """{checked_at, missed, status, market_date, last_scan, catch_up}. The site reads `missed`; the Brain can read
    `status` and `last_scan`. catch_up is true when the newest closed session has no scan, so the workflow asks
    for one (the scan's own gate makes a duplicate request a no-op)."""
    now = now.astimezone(timezone.utc) if now.tzinfo else now.replace(tzinfo=timezone.utc)
    missed = missed_weekdays(scan_dates, now)
    have = sorted(set(scan_dates))
    rep = {"checked_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "missed": [d.isoformat() for d in missed],
           "status": "missed" if missed else "ok", "market_date": market_date(now).isoformat(),
           "last_scan": have[-1].isoformat() if have else None, "catch_up": bool(have) and need_scan(have, now)}
    if arb_as_of is not None:
        rep["arb"] = arb_freshness(arb_as_of, now)
    cal = calendar_warnings(now.date())
    if cal:
        rep["calendars"] = cal
    if incomplete and incomplete.get("note"):  # the newest scan ran, but the price source refused too many tickers
        rep["incomplete"] = {k: incomplete.get(k) for k in ("date", "refused", "requested", "note")}
    return rep


def latest_incomplete(summary_file: Path) -> dict | None:
    """{date, refused, requested, note, ...} from the site summary when the newest scan is marked incomplete."""
    try:
        summary = json.loads(summary_file.read_text())
    except (OSError, ValueError):
        return None
    inc = summary.get("incomplete") if isinstance(summary, dict) else None
    return {"date": summary.get("asof"), **inc} if isinstance(inc, dict) else None


def _gh_output(line: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(line + "\n")


def main(argv=None) -> int:
    args = sys.argv[1:] if argv is None else list(argv)
    now = _now()
    dates = scan_dates_from_git()
    if "--need-scan" in args:
        need = need_scan(dates, now, branch_exists=pending_pull_request)
        line = f"need={'true' if need else 'false'}"
        print(f"{line} (market date {market_date(now).isoformat()}, last scan "
              f"{dates[-1].isoformat() if dates else 'none'})")
        _gh_output(f"session={market_date(now).isoformat()}")  # the scan can pin its label to it (SCAN_SESSION)
        _gh_output(line)
        return 0
    if "--accept-scan" in args:  # one check, no retry: a wrong label fails the job and nothing is committed
        asked = asked_session(now)
        scan = ROOT / "data" / "latest_scan.json"
        result = json.loads(scan.read_text()) if scan.exists() else {}
        label = result.get("date")
        if not accept_scan(label, asked):
            print(f"Scan labelled {label} but the gate asked for {asked.isoformat()}: not publishing a repeat scan.",
                  file=sys.stderr)
            return 1
        # A Daily scan commit would suppress every later backup, even for a partial result.
        if result.get("incomplete") or result.get("dropped_baskets"):
            print(f"Scan {label} incomplete or missing a basket, withholding publication.", file=sys.stderr)
            return 1
        if os.environ.get("SCAN_SESSION"):  # nightly job, including backups and catch-up
            report = ROOT / "reports" / f"{asked.isoformat()}.md"
            if not result.get("table") or not result.get("ledger") or not report.is_file():
                print(f"Scan {label} missing stock table, ledger or report, withholding publication.", file=sys.stderr)
                return 1
        print(f"scan label {label} is the session asked for")
        return 0
    arb_as_of = read_arb_as_of(ROOT / "site" / "data" / "arb.json")
    rep = build_report(dates, now, arb_as_of, latest_incomplete(ROOT / "site" / "data" / "summary.json"))
    if rep.get("arb", {}).get("unreadable"):  # reported, not fatal: the file is optional
        print("Arb prices unreadable: site/data/arb.json is malformed.", file=sys.stderr)
    # Keep full details in the daily report. Group annotations by expiry at a few milestones.
    expiring = {}
    for stem, (_, last) in calendars.coverage().items():
        if (last - now.date()).days in (CALENDAR_WARN_DAYS, 30, 7, 0):
            expiring.setdefault(last, []).append(stem)
    for last, stems in sorted(expiring.items()):
        print(f"::warning::Trading calendars ending {last}: {', '.join(sorted(stems))}. "
              "Extend data/calendars and coverage.json.", file=sys.stderr)
    if rep.get("incomplete"):  # reported, not fatal: the scan ran, the sentence says what it is missing
        print(rep["incomplete"]["note"], file=sys.stderr)
    if rep.get("arb", {}).get("stale"):
        # reported, not fatal: the arb refresh step fails its own job when it breaks
        print(f"Arb prices stale: site/data/arb.json as of {rep['arb']['as_of']}.", file=sys.stderr)
    _gh_output(f"catch_up={'true' if rep['catch_up'] else 'false'}")
    out = ROOT / "site" / "data" / "watchdog.json"
    out.write_text(json.dumps(rep, indent=1) + "\n")
    if scan_job_failed(rep):
        print("Scan missed on " + ", ".join(rep["missed"]) + ". The nightly scan did not commit by 12:00 UTC the next day.", file=sys.stderr)
        return 1
    if rep["missed"]:
        print("Watchdog ok: a later scan is in. Still missing " + ", ".join(rep["missed"]) + ".", file=sys.stderr)
        return 0
    print("Watchdog ok: no missed scans in the last %d days." % LOOKBACK_DAYS)
    return 0


def scan_job_failed(rep: dict) -> bool:
    """Old holes stay in the public report. The job fails only when no later scan has committed.

    The site keeps reading `missed`. A hole on 2026-11-25 does not fail the 2026-12-05 job once
    2026-12-04 has a Daily scan commit. A hole on the newest scanned day still fails it.
    """
    missed = rep.get("missed") or []
    if not missed:
        return False
    last = rep.get("last_scan")
    if not last:
        return True
    return last <= max(missed)


if __name__ == "__main__":
    raise SystemExit(main())
