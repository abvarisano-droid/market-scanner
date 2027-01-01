"""Offline replay of the actual UTC schedules. Only SPY, job durations and delivery are simulated."""
import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pandas as pd
import pytest
import yaml

from scanner import pipeline, watchdog

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github/workflows"
DAY = timedelta(days=1)
MIN = timedelta(minutes=1)
NEW_YEAR = date(2027, 1, 1)
MLK = date(2027, 1, 18)


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), timezone.utc)


def schedule(name):
    rules = yaml.safe_load((WORKFLOWS / name).read_text())[True]["schedule"]
    for rule in rules:
        minute, hour, dom, month, weekdays = rule["cron"].split()
        assert dom == month == "*"
        first, last = map(int, weekdays.split("-"))
        yield int(hour), int(minute), range(first, last + 1)


def starts(first, last, name="daily-scan.yml"):
    rules = list(schedule(name))
    for i in range((last - first).days + 1):
        day = first + i * DAY
        for hour, minute, weekdays in rules:
            if day.isoweekday() in weekdays:
                yield at(day, hour, minute)


def probe(monkeypatch, start, session, ready):
    """Run the real wait loop with instantaneous requests and a clock advanced by sleep."""
    now = start

    def advance(seconds):
        nonlocal now
        now += timedelta(seconds=seconds)

    def prices(tickers, period):
        assert tickers == ["SPY"]
        if ready is None:
            return {}
        bar = session if now >= ready else session - DAY
        return {"SPY": pd.DataFrame({"Close": [100.]}, index=pd.DatetimeIndex([bar]))}

    monkeypatch.setattr(pipeline.data, "prices", prices)
    monkeypatch.setattr(pipeline, "_sleep", advance)
    spy = pipeline._wait_for_session(pd.Timestamp(session))
    assert pipeline._asof(spy, session=pd.Timestamp(session)).date() == session
    return now


def test_new_year_late_bar_and_missing_backup(monkeypatch):
    session = NEW_YEAR - DAY
    first = at(NEW_YEAR, 2, 2)
    assert watchdog.market_date(first) == session
    # Stress case beyond the incident report: backup never arrives and SPY appears at 07:25.
    ready = at(NEW_YEAR, 7, 25)
    with pytest.raises(pipeline.StaleSession):
        probe(monkeypatch, first, session, ready)
    rescue = [s for s in starts(NEW_YEAR, NEW_YEAR) if at(NEW_YEAR, 7, 12) < s < at(NEW_YEAR, 8)]
    assert rescue, "no independent morning start after the missing 03:47 backup"
    assert watchdog.market_date(rescue[0]) == session
    assert probe(monkeypatch, rescue[0], session, ready) == at(NEW_YEAR, 7, 28)


def test_calendar_delayed_dropped_and_reordered(monkeypatch):
    first, last = date(2026, 12, 28), date(2027, 1, 31)
    # Independent winter calendar. Include the next open after the last Friday.
    days = [first + i * DAY for i in range((last - first).days + 2)]
    sessions = [d for d in days if d.weekday() < 5 and d not in (NEW_YEAR, MLK)]
    deadlines = dict(zip(sessions, [at(d, 14, 30) for d in sessions[1:]]))
    assert len(deadlines) == 23
    have = {date(2026, 12, 24)}
    finished = {}
    events = []
    for planned in starts(first, last):
        # Drop both original slots on Fridays. On other nights alternate drops and 0..6h delays.
        if (planned.isoweekday(), planned.hour) in {(5, 21), (6, 3)}:
            continue
        delay = (planned.day + planned.hour) % 8
        if delay != 7:
            events.append(planned + delay * 60 * MIN)
    free = at(first, 0)
    for arrival in sorted(events):
        start = max(arrival, free)  # serialized gate sees the preceding result
        session = watchdog.market_date(start)
        if not watchdog.need_scan(have, start):
            continue
        assert session in deadlines and session not in finished
        ready = at(session + DAY, 5 if session.weekday() == 4 else 3)
        try:
            fresh = probe(monkeypatch, start, session, ready)
        except pipeline.StaleSession:
            free = start + 15 * MIN
            continue
        free = fresh + 60 * MIN
        assert free < deadlines[session], (session, free)
        have.add(session)
        finished[session] = free
    assert finished.keys() == deadlines.keys()


def test_six_hour_delay_and_summer_open():
    # Even losing both original starts, leave the full job budgets up to land before 13:30.
    thursday = date(2027, 6, 10)
    friday = thursday + DAY
    times = [t for t in starts(friday, friday) if t.hour < 14]
    assert at(friday, 3, 47) in times
    assert any(3 < t.hour and t + (360 + 115) * MIN < at(friday, 13, 30) for t in times)
    assert all(watchdog.market_date(t + 360 * MIN) == thursday for t in times)


def test_outage_and_dropped_starts_remain_visible(monkeypatch):
    day = date(2027, 1, 8)
    have = [day - DAY]
    for start in sorted(starts(day, day + DAY)):
        if start < at(day, 21):
            assert not watchdog.need_scan(have, start)  # Thursday already finished
            continue
        assert watchdog.need_scan(have, start)
        with pytest.raises(pipeline.BenchmarkRefused):
            probe(monkeypatch, start, day, None)
    saturday, = starts(day + DAY, day + DAY, "scan-watchdog.yml")
    report = watchdog.build_report(have, saturday + 360 * MIN)
    assert report["missed"] == [day.isoformat()] and report["catch_up"]
    # No dispatch delivered before the next close. Old holes are reported but never backfilled.
    monday = day + 3 * DAY
    report = watchdog.build_report(have + [monday], at(monday, 23))
    assert report["missed"] == [day.isoformat()] and not report["catch_up"]


@pytest.mark.parametrize("partial", [
    {"incomplete": {"requested": 100, "refused": 50}},
    {"dropped_baskets": [{"name": "Dow Jones", "reason": "no price data"}]},
    {"ledger": []},
    {"table": []},
])
def test_correct_label_alone_cannot_publish_half_a_nightly_scan(tmp_path, monkeypatch, partial):
    day = "2026-12-31"
    monkeypatch.setattr(watchdog, "ROOT", tmp_path)
    monkeypatch.setattr(watchdog, "_now", lambda: at(NEW_YEAR, 7, 13))
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda: [date(2026, 12, 30)])
    monkeypatch.setenv("SCAN_SESSION", day)
    (tmp_path / "data").mkdir()
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / f"{day}.md").write_text("report")
    scan = tmp_path / "data/latest_scan.json"
    good = {"date": day, "incomplete": None, "dropped_baskets": [], "ledger": [{}], "table": [{}]}
    scan.write_text(json.dumps({**good, **partial}))
    assert watchdog.main(["--accept-scan"]) == 1
    scan.write_text(json.dumps(good))
    assert watchdog.main(["--accept-scan"]) == 0
    (tmp_path / "reports" / f"{day}.md").unlink()
    assert watchdog.main(["--accept-scan"]) == 1


def test_half_day_and_holiday_backups():
    eve = date(2026, 12, 24)
    assert eve in watchdog.us_early_closes(2026)
    assert watchdog.market_date(at(eve, 18)) == eve - DAY  # gate conservatively waits for 16:00 NY
    for start in starts(eve, eve + 2 * DAY):
        if start >= at(eve, 21):
            assert watchdog.market_date(start) == eve
            assert watchdog.need_scan([], start, branch_exists=lambda d: False)
            assert not watchdog.need_scan([], start, branch_exists=lambda d: True)
            assert not watchdog.need_scan([eve], start)


def test_last_winter_backup_leaves_time_for_the_book():
    workflow = yaml.safe_load((WORKFLOWS / "daily-scan.yml").read_text())
    before_book_finishes = sum(workflow["jobs"][job]["timeout-minutes"] for job in ("gate", "scan"))
    morning = date(2027, 1, 5)
    backups = [t for t in starts(morning, morning) if t.hour < 14]
    assert max(backups) + (360 + before_book_finishes) * MIN < at(morning, 14, 30)
