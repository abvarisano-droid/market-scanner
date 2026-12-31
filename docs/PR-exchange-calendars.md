# Count every window in its own exchange's sessions

## What changes
- `scanner/calendars.py` loads `data/calendars/*.csv` and `coverage.json` (2026-10-01 to 2027-12-31).
- Foreign windows count the exchange's own sessions, never sessions inferred from other listings
  (`scanner/tracker.py` `_calendar`). A lost local session is held, then published as could not be graded.
- Benchmark rule: SPY on the stock's exit date; when NYSE was shut that day, the last NYSE session before it.
  Never a later close. That close must be in the download, otherwise the window is held (`_spy_day`).
- No calendar (KRX, Shenzhen, Bombay) or a date outside a file: held with the exchange named.
- The hold clock, repeat calls (`once`) and the late mark use the exchange's sessions, early closes and zone.
  US early closes come from `nyse.csv` only; the hand list in `scanner/paper/nyse_calendar.py` is gone.
- The watchdog warns (`::warning::`, `calendars` in watchdog.json) 60 days before any file ends.
- Stock page shows the final reason of a window that could not be graded; the weekly rate if misses uses the
  scorecard's pool and repeat rule (`counted_if_misses`). Exports without the flag keep the old formula.

## Evidence (offline, 2026-12-31)
- New tests: 17 in `tests/test_exchange_sessions.py` (14 failed before the fix), 4 in
  `tests/test_weekly_repeats.py` (3 failed before), 1 in `tests/test_audit_calendar.py`.
- Three existing assertions corrected to the calendar files: Tokyo was open on 2026-11-27, HKEX closed at
  12:00 on 2026-12-24, KRX calls in the end-to-end test are held and counted as pending.
- Full suite (8 parallel shards): 1,077 passed, 5 skipped, 2 failed. `test_cache_bust` needs `origin/main`
  (absent here; it passes with this branch's HEAD standing in). `test_real_pacing_holds_the_rate_with_many_workers`
  is a timing test that fails under the parallel load and passes alone (16 of 16), before and after the change.
- Simulators: 21 paths and 10 paths unchanged against the previous tracker; the only wrong grade is the
  frozen correction (75 window-nights). Five 80-night paths in `tests/test_hold_last_check.py` pass. Ten new
  foreign paths (`scripts/audit_calendar.py`): 0 wrong window-nights, 0 due without a hold.
- 40 stored nights (`scripts/audit_hold_history.py`): 5-day 526/1,021 becomes 527/1,023 (51.52% both),
  20-day 227/430 (52.79%) unchanged, 60-day none due.
- Migration replay: all 2,645 published grades unchanged. Rollback once on a copy: 0 published windows
  differ after going back and forward (`docs/ROLLBACK.md`).

## Open
- No KRX calendar; Korean windows are held, then could not be graded. Owner question in `docs/OWNER-QUESTION.md`.
- Euronext and Milan half-day times are `unknown`, so those days give no late mark.
- Not run here: live downloads, CI, `scripts/verify.sh` end to end, a nightly scan.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
