import json
from datetime import date, datetime, timezone, timedelta

from scanner import watchdog as w


def utc(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)


WEEK = [date(2026, 10, d) for d in (19, 20, 21, 22, 23, 26, 27, 28, 29, 30)]  # Mon..Fri x2


def test_normal_week_not_flagged():
    assert w.missed_weekdays(WEEK, utc(2026, 10, 31, 13, 7)) == []


def test_seeded_missed_day_flagged():
    scans = [d for d in WEEK if d != date(2026, 10, 28)]
    assert w.missed_weekdays(scans, utc(2026, 10, 31, 13, 7)) == [date(2026, 10, 28)]


def test_boundary_next_day_noon_utc():
    scans = [d for d in WEEK if d != date(2026, 10, 30)]
    assert w.missed_weekdays(scans, utc(2026, 10, 31, 11, 59)) == []
    assert w.missed_weekdays(scans, utc(2026, 10, 31, 12, 0)) == [date(2026, 10, 30)]


def test_weekends_not_flagged():
    # Friday scanned, nothing Sat/Sun; Monday 13:07 must not flag Sat or Sun
    assert w.missed_weekdays(WEEK, utc(2026, 11, 2, 13, 7)) == []
    # Friday's scan missing is due Saturday noon, flagged then
    scans = [d for d in WEEK if d != date(2026, 10, 30)]
    assert w.missed_weekdays(scans, utc(2026, 11, 2, 13, 7)) == [date(2026, 10, 30)]


def test_holidays_not_flagged():
    assert date(2026, 11, 26) in w.us_market_holidays(2026)  # Thanksgiving
    assert date(2026, 4, 3) in w.us_market_holidays(2026)  # Good Friday
    assert date(2026, 7, 3) in w.us_market_holidays(2026)  # July 4 observed
    scans = [date(2026, 11, d) for d in (23, 24, 25, 27)]
    assert w.missed_weekdays(scans, utc(2026, 11, 28, 13, 7)) == []
    assert w.missed_weekdays(scans + [], utc(2026, 11, 28, 13, 7), since=date(2026, 11, 23)) == []


def test_empty_history_and_pre_history_ignored():
    assert w.missed_weekdays([], utc(2026, 10, 31, 13)) == []
    assert w.missed_weekdays([date(2026, 10, 29), date(2026, 10, 30)], utc(2026, 10, 31, 13)) == []


def test_lookback_window():
    scans = [date(2026, 9, 1), date(2026, 10, 30)]
    old = w.missed_weekdays(scans, utc(2026, 10, 31, 13))
    assert old and min(old) >= date(2026, 10, 21)


def test_old_miss_does_not_fail_the_job_after_a_later_scan():
    assert w.scan_job_failed({"missed": ["2026-11-25", "2026-11-27"], "last_scan": "2026-12-04"}) is False


def test_a_miss_with_no_later_scan_fails_the_job():
    assert w.scan_job_failed({"missed": ["2026-12-04"], "last_scan": "2026-12-03"}) is True
    assert w.scan_job_failed({"missed": ["2026-12-04"], "last_scan": None}) is True
    assert w.scan_job_failed({"missed": [], "last_scan": "2026-12-04"}) is False


def test_old_hole_plus_a_newer_hole_with_no_scan_after_it_stays_red():
    # An old hole plus a newer hole, with no scan after the newer hole, stays red.
    assert w.scan_job_failed({"missed": ["2026-11-25", "2026-12-04"], "last_scan": "2026-12-03"}) is True


def test_morning_after_a_miss_stays_listed_after_a_later_scan():
    scans = [d for d in WEEK if d != date(2026, 10, 30)]
    morning = w.build_report(scans, utc(2026, 10, 31, 13, 7))
    assert morning["status"] == "missed"
    assert morning["missed"] == ["2026-10-30"]
    assert w.scan_job_failed(morning) is True

    later = w.build_report(scans + [date(2026, 11, 2)], utc(2026, 11, 3, 13, 7))
    assert "2026-10-30" in later["missed"]
    assert w.scan_job_failed(later) is False


def test_report_shape():
    rep = w.build_report([d for d in WEEK if d != date(2026, 10, 28)], utc(2026, 10, 31, 13, 7))
    assert {k: rep[k] for k in ("checked_at", "missed", "status")} == {"checked_at": "2026-10-31T13:07:00Z", "missed": ["2026-10-28"], "status": "missed"}
    json.dumps(rep)


def test_git_subject_parser(tmp_path):
    import subprocess
    run = lambda *a: subprocess.run(a, cwd=tmp_path, check=True, capture_output=True)
    run("git", "init", "-q")
    for s in ("Daily scan 2026-10-29", "other", "Daily scan 2026-10-30"):
        run("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-qm", s)
    assert w.scan_dates_from_git(tmp_path) == [date(2026, 10, 29), date(2026, 10, 30)]


def test_git_subject_parser_accepts_squash_merge_titles(tmp_path):
    # PRs are squash-merged, so GitHub appends " (#57)" to the title
    import subprocess
    run = lambda *a: subprocess.run(a, cwd=tmp_path, check=True, capture_output=True)
    run("git", "init", "-q")
    for s in ("Daily scan 2026-12-09 (#56)", "Watchdog 2026-12-10 (#58)", "Daily scan 2026-12-10 (#57)"):
        run("git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "--allow-empty", "-qm", s)
    assert w.scan_dates_from_git(tmp_path) == [date(2026, 12, 9), date(2026, 12, 10)]
