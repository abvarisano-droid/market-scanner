# Going back from exchange calendars

The change is three commits: `7bf9058d` (tracker, calendars, watchdog), `17d1f29c` (site and export),
`8eaacfe3` (ten-path simulator). Going back is a revert, never a reset or a history rewrite.

**Kept:** every published grade, every window published as could not be graded, every stored entry date and
entry close, `data/picks.csv` and its chain, `data/published.csv`, the snapshots. The tracker freezes what the
last scan published (`_freeze`), and both versions store the same fields.

**Lost while back:** foreign windows count sessions from other listings with the same suffix again, SPY is read
at the last close on or before a foreign exit even when the NYSE close is missing, KRX windows are graded on
that guess, early closes outside the US are ignored and the weekly rate if misses uses the raw count. Any window
first graded while back keeps that grade after going forward (a published grade stands).

**Steps** (on a branch, open a PR, never on main):
1. `git revert --no-edit 8eaacfe3 17d1f29c 7bf9058d`
2. `python -m pytest -q` and `python scripts/check_call_log.py`
3. Forward again: `git revert --no-edit HEAD` (the revert of the revert), then the same checks.

**Tested once on a copy** (a throwaway worktree, 2026-12-31, offline, prices from the stored chart and spark
proxies plus flat SPY nights, `scripts/rollback_check.py`): forward on 2026-12-30, back on 2026-12-31, forward
on 2027-01-04. All 2,653 windows published on the first night were identical after going back and forward again
(0 missing, 0 changed), and so were all 2,645 published in the 2026-12-29 scan. Three KRX windows (000270.KS
20d of 11-30, 000270.KS 5d and 035420.KS 5d of 12-21) were first graded on the back night by the old guess and
then stood. Real downloads were not used.
