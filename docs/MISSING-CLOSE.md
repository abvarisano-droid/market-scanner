# Missing closes and short downloads in grading

For the owner to decide. Nothing in the grading code is changed by this note. Code: `scanner/tracker.py` 247-264.

## What happens today
A call is graded from its entry close (the first day after the signal when both the stock and SPY closed). The
5, 20 and 60 day windows are then counted in **the stock's own closes**, not in market sessions, and every grade is
worked out again each night from that night's download.

Made-up example, run through `tracker.evaluate` as it is today. A Bullish call, SPY flat at 100 all week. The stock
closes 100 on Tue 5 Jan (entry), then 101, 102, 103, 104, 103, 97 on the next six sessions.

| That night's download | 5 day end | 5 day result |
|---|---|---|
| Every close | Tue 12 Jan, 103 | +3.0%, a win |
| No close for Thu 7 Jan | Wed 13 Jan, 97 | -3.0%, a loss |
| Ends on Mon 11 Jan | none | no grade (a published grade disappears) |
| Starts on Wed 6 Jan | Wed 13 Jan, from a 101 entry | -4.0%, a loss on a different entry |

So one missing close pushes the window a session later and can turn a gain into a loss, and a download that is
shorter than the night before can erase a grade or move the entry. Only a stock with no price at all, or an
incomplete scan, keeps its published grades (`_keep_published`); a short or gappy series does not.

## How many stored rows could be affected
Counted from the repository on 2026-12-31 (scripts kept outside the repo; counts are row x window):
- The stored ledger (`data/latest_scan.json`, scan of 2026-12-29) has 1,818 graded 5 day and 823 graded 20 day windows
  (no 60 day window has closed yet).
- **Missing close inside a graded window: 8 of the 5 day and 15 of the 20 day windows**, on 10 tickers: 6098.T, 7203.T,
  7267.T, 9983.T, BHARTIARTL.NS, ITC.NS, SBIN.NS, BBDC4.SA, PETR4.SA and ACH. Nine of them are foreign listings, so
  most gaps are local holidays on days the US market was open, not download errors. 7 and 6 windows could not be
  checked (no dated daily bars that far back).
- The other way round, 43 of the 5 day and 95 of the 20 day windows count a close on a day the US market was shut
  (a foreign session on a US holiday), so they end a session early in US terms.
- **Short download:** every one of the 2,641 graded windows is worked out again each night and is exposed.
- **Seen in the history:** across 39 pairs of consecutive stored scans, 9 published 5 day grades went empty the
  next night (KPTI, ACH, PCRX three times, SNDK three times) and 2 changed sign (URG, ADAM; ADAM went from +5.6 to
  -0.8 points between the two runs labelled 2026-12-21). The cause cannot be proven from the stored files: ledgers
  from then did not store the entry date, and some of these predate the stopped-stock rules.

Limits: the stock dates come from `data/charts.json` (a separate download, 2026-12-30), and SPY's sessions from
the NYSE calendar in `scanner/watchdog.py`, not from SPY's own bars. Treat the counts as close, not exact.

## Two choices
**A. Count windows in shared sessions and carry a missing close forward.** The window is the next 5, 20 or 60
sessions when SPY traded; a stock with no close that day is held at its last real close. One rule for every market.
Price: a grading rule change, so a new `RULE_VERSION` and its date on the Track record page, plus tests. To keep
published grades as they are, it applies only to windows not yet graded, so the record mixes two rules for a while.
Up to 161 stored windows (the 23 gap windows and the 138 that count US holidays, which can overlap) would read differently under it,
and under the never-change-a-grade rule they stay as published.

**B. Keep the rule, freeze what is published.** Windows are still counted in the stock's own closes, but once a
window is graded the published grade stands; a later shorter or gappy download can neither erase nor change it.
A window with a gap gets a visible mark instead. Price: a smaller change (the same keep step used for missing
stocks, applied to every graded window, plus the mark and tests), no rule version. The window stretch stays: a
missing close still makes that call's window longer than SPY's, now shown rather than fixed, and a wrong first
grade (from a gappy first download) is frozen too.

## Candidate on branch `claude/bad-close-hold` (2026-12-31, for the owner to decide)
Choice B, plus a limit on holds. Nothing stored was rewritten; the rules apply from the first night it runs.
- **Entry stored once.** The entry date and entry close are stored the first night they are known (`entry_date`,
  `entry_close` in the ledger) and kept from then on. A download that starts after the entry or lacks it cannot
  replace them: that night the due windows are held ("the download lacks the entry close of DATE"). An old row
  without a stored entry whose download starts after the signal is held as "no stored entry", never guessed.
  Returns are worked out on the night's own series from the stored entry date, so a dividend or split adjustment
  applies to both ends (dividing a re-adjusted close by a stored unadjusted one would misgrade after a split).
- **A bad close is one missing day.** `data._split` keeps such a ticker out of the scan as before (no pick changes),
  records its bad dates and passes the other days to grading only. A window is held only when the bad day is the
  entry or lies inside a window that is due and not yet graded (`tracker.evaluate`).
- **Holds have a limit.** A held window carries `held_<w>` (the reason) and `held_since_<w>` (first night held).
  After `HOLD_SESSIONS` = 10 sessions it gets the published state `ungradable_<w>` = "could not be graded: bad price
  data on DATE". The scorecard counts it as `ungradable_<w>`, outside n and the hit rate, never as a hit.
- **Published stands.** Every window the last scan graded, or published as could not be graded, keeps its excess
  return and grade (the hit follows the current cost rule, as before), however short or gappy the night's download.
- **Stopped stocks.** A stock with an old bad close and its history kept is graded exactly like one without. A stock
  with nothing usable left counts silent scans and is taken for stopped after `STOPPED_SCANS` = 3, as before 129567d0.
- **Page.** The Track record page lists every held window (ticker, window, reason, since when) and every window that
  could not be graded; the sample size says how many calls could not be graded. The overdue count
  (`export_site.overdue_ungraded`) now counts a call when any of its 5, 20 or 60 day windows is overdue.
- **Freshness.** The badge says "Fresh" only after `watchdog.json` loaded with a list of missed days; while it loads
  it says "Checking for missed scans", and when it fails "Missed-scan check could not be read".

### What the owner still decides
- `RULE_VERSION` is left at 2 in this candidate. Proposed: 3, with `RULE_DATE` the merge date, described as "3: as 2,
  and a published grade never changes, the entry close is stored the first night it is known, a bad close is one
  missing day, and a window it blocks is held for at most 10 sessions, then counted as could not be graded, never as
  a hit." Weekly snapshots from then on would carry 3.
- Proposed sentence for "How calls are graded" on the Track record page: "Once a grade is published it stands. If a
  price is bad (zero, negative or infinite) on the entry day or inside a window that is not graded yet, that window
  is held and listed on this page with its reason and since when; after 10 sessions it is published as could not be
  graded, counted on its own and never as a hit." The page does not carry this sentence yet; it shows the held list.

### Replay of every stored night (`docs/hold-replay-2026-12-31/`)
Old code (a5c0bd24) and new code each graded the 40 stored nights, each night from that night's call log and the
ledger the night before published. The nightly downloads are not stored, so prices come from `data/charts.json`
(2026-12-30) and SPY from `spy_spark` of the 2026-12-29 scan, cut at each night: close to the real inputs, not equal.
- **No published window reads differently under the new code** (0 of all windows published the night before).
- No window that was not yet published reads differently either: on these prices there is no bad close and no
  download that starts after an entry, so old and new grade the same windows the same way, with the same entries.
- 43,333 row x window values differ, all on windows already published: the old code works them out again from the
  night's prices and the new code keeps them. 43,331 move the excess return only (median 0.0005 points), 2 turn
  a hit into a miss under the old code: ADAM swing 5 day (signal 2026-12-11, night 2026-12-21) and BAS.DE short-term
  20 day (signal 2026-11-23, night 2026-12-22). PCRX reads the same under both on every night.
