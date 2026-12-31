# Going back from exchange calendars

Rehearse in a clean, disposable copy on a local branch. Record the starting revision and the single rollback revision outside the copy. Never restore an old ledger or reset history. Published grades, final ungradable outcomes, stored entries, picks, publication times and snapshots must survive both directions.

The old engine infers sessions from peer bars and can carry an earlier SPY price past a missing close. It loses exchange-specific repeats, holiday protections, local forecasts and hold reporting. Any grade first published while back will stand. Keep the replay offline.

## Back

These 14 subjects identify the functional changes and dependent tests, newest first. The supplied KRX research file, the replay tool and audit notes can stay. In Bash, run the following from the root. If history was squashed, stop and identify the combined changes before attempting a revert. Never select a merge parent by guesswork.

```bash
set -eu
test -z "$(git status --porcelain)"
start=$(git rev-parse HEAD)
targets=()
while IFS= read -r subject; do
  mapfile -t matches < <(git log --format='%H %s' "$start" | awk -v s="$subject" 'substr($0,42)==s {print $1}')
  test "${#matches[@]}" = 1 || { echo "Check subject $subject"; exit 1; }
  targets+=("${matches[0]}")
done <<'SUBJECTS'
Check historical chart gaps against covered exchange sessions
Hold unverified legacy entries and check US same-day windows against sessions
Show active holds and local evaluation dates in stock history and static HTML
Require the scheduled SPY close for open excess returns
Grade KOSPI and KOSDAQ on KRX sessions and honor special closes
Reproduce every changed repeat selection and sweep joint entries from raw CSV dates
Preserve the missing entry hold when calendar coverage ends
Group calendar expiry warnings at 60, 30, 7 and zero days while retaining daily details
Hold missing SPY entries on scheduled joint sessions within coverage
Exclude stray weekday holiday bars from covered US sessions and hold ages
Exercise 22 independent calendar paths and repeated watchdog runs
Add ten foreign-calendar paths over 80 nights with an independent oracle
Show the final reason on the stock page and filter weekly repeats like the scorecard
Count every window in its own exchange's sessions from data/calendars
SUBJECTS
git revert --no-commit "${targets[@]}"
git commit -m 'Temporarily roll back exchange calendar grading'
back=$(git rev-parse HEAD)
python3 scripts/check_call_log.py --base "$start" --strict
```

On conflict, stop and inspect the changes. Use `git revert --abort` for an active sequence. Check the suite with `python3 -m pytest -q` in both states. The cache-version test needs a real local origin/main ref.

## Forward

Use the saved rollback revision, even if HEAD moved. With no intervening work the following checks require identical trees. If later scans or other changes intervened, compare the affected code paths separately and keep the newer data.

```bash
git revert --no-edit "$back"
git diff --exit-code "$start" HEAD
test "$(git rev-parse "$start^{tree}")" = "$(git rev-parse HEAD^{tree})"
python3 scripts/check_call_log.py --base "$start" --strict
```

For a rollback already made as separate reverts, undo **each** revert in reverse creation order. The old three-commit procedure restored only the tracker and left nine files different when it undid just HEAD.

## Offline rehearsal

A disposable copy at “Check historical chart gaps against covered exchange sessions” rolled back 28 files in one commit. Reverting that commit restored the complete Git tree. Both strict log checks passed for 2,290 calls.

Using `python3 -m scripts.rollback_check`, start with `--night 1 --out /tmp/forward.json`, then use `--night 2 --prior /tmp/forward.json --out /tmp/back.json` while back and `--night 3 --prior /tmp/back.json --out /tmp/restored.json` after restoring. Use fresh temporary paths. Compare adjacent files with `--compare A.json B.json`. These nights use chart proxies and extend SPY flat beyond December 29.

| State | Date | Published windows | Prior windows missing or changed |
|---|---|---:|---:|
| Stored | 2026-12-29 | 2,645 | |
| Forward | 2026-12-30 | 2,656 | 0 |
| Back | 2026-12-31 | 2,656 | 0 |
| Restored | 2027-01-04 | 2,656 | 0 |
