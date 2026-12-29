# Second read of the backtest fixes (2026-12-29)

Reviewed: commits 302350bb ("Track record: count each bet once...") and 4b1d6aa4 ("Backtest: thirty names
sold on one day..."), applied with `git am` on top of de7fe80f. Written by a second session; nothing in
the site, `scanner/` or `tests/` was changed by this review.

Not investment advice. Every figure below is a replay of `data/latest_scan.json` (scan of 2026-12-28,
39 trading days of calls, "still noise").

## What could not be run here

- pandas, numpy, pytest, hypothesis and playwright are not installed, and there is no network.
- So `tests/test_bias_tracker.py`, `tests/test_tracker.py`, `tests/test_record.py` (its pandas part) and
  every other test that imports pandas or numpy were NOT run. `tracker.scorecard` itself was not run.
- What was run: a small stand-in for pytest (approx, raises, xfail, simple fixtures) on the 42 test
  modules that load without pandas. The scripts are in `scripts/second_read/`.

## 1. Statistics

### Recomputed numbers (own code, `scripts/second_read/recompute.py`)

"old" is the stored record (alpha > 0, every graded row). "claimed" is the patch's `record.independent`
plus `record.is_hit`. "mine" is a separate implementation (group by ticker and direction, walk entries in
date order, count a call only if its entry is on or after the grading close of the last counted one).
Ranges are 95% Wilson; CP is the exact Clopper-Pearson range as a check on small n.

| Lens, window | old | claimed | mine | mine, Wilson | mine, CP |
|---|---|---|---|---|---|
| swing 20d | 201/325 61.8% (56.5 to 67.0) | 68/129 52.7% (44.1 to 61.1) | 68/129 52.7% | 44.1 to 61.1 | 43.7 to 61.6 |
| short_term 20d | 169/325 52.0% | 134/258 51.9% | 134/258 51.9% | 45.9 to 58.0 | 45.7 to 58.2 |
| mispricing 20d | 82/166 49.4% | 32/65 49.2% | 32/65 49.2% | 37.5 to 61.1 | 36.6 to 61.9 |
| swing 5d | 358/685 52.3% | 168/321 52.3% | 168/321 52.3% | 46.9 to 57.7 | 46.7 to 57.9 |
| short_term 5d | 367/685 53.6% | 272/537 50.7% | 272/537 50.7% | 46.4 to 54.9 | 46.3 to 55.0 |
| mispricing 5d | 208/363 57.3% | 83/161 51.6% | 83/161 51.6% | 43.9 to 59.1 | 43.6 to 59.5 |
| all lenses 20d | 452/816 55.4% | 224/427 52.5% | 224/427 52.5% | 47.7 to 57.2 | 47.6 to 57.3 |
| all lenses 5d | 933/1733 53.8% | 505/973 51.9% | 505/973 51.9% | 48.8 to 55.0 | 48.7 to 55.1 |

My set of kept calls is identical to the patch's in all eight cells. Average excess (before costs) on the
kept calls: swing 20d +1.56 points (old +3.82), short_term 20d +0.77 (old -0.13), mispricing 20d -0.17
(old -0.15). No 60d grade exists yet.

Most of the swing 20d drop comes from removing repeats (alpha > 0 on the kept calls: 69/129). The cost
rule moves one call (69 to 68).

### Is leaving out repeats the right correction?

Yes in direction, and it keeps the right ones: the kept call is the first of each run, chosen by date,
never by outcome, so it does not select winners. The cut-off is right too: a repeat that enters on the
grading close of the counted call shares no return days with it. Remaining issues:

1. Same-day dependence is now the larger problem (worst first). Calls that enter on the same day share
   one market move. Clustered by entry day (`scripts/second_read/cluster.py`), swing 20d has a design
   effect of 3.5: 129 bets behave like about 36, and the range is about 36.5% to 68.9%, not 44.1 to 61.1.
   All 129 swing 20d bets entered on only 11 days, so even this estimate is rough. short_term 5d: effect
   2.4; swing 5d: 4.2. The README says "the true range is wider"; it is much wider for swing.
2. The kept set throws away information rather than using it. Averaging each run into one result, or a
   range clustered by ticker and day, would keep all 325 rows. Not wrong, just less precise.
3. `independent` counts sessions on the NYSE calendar (`tracker.trading_day_after`), but grades count the
   stock's own bars. For a foreign stock with its own holidays the 20 bar window can end after NYSE+20,
   so a repeat can be counted while it still overlaps by a day or two. Small.
4. In the all-lens block, a Bullish and a Bearish call on one ticker on one day are kept as two bets.
   With the cost rule both can be misses. Strict version (one bet per ticker): all 20d 212/404 52.5%.
5. Selection happens after dropping ungraded rows, so if the first call of a run is ungraded a later
   repeat is counted. Does not happen in today's data.

### Is the range right for small n?

`record.wilson` matches the textbook Wilson formula, and it agrees with the exact Clopper-Pearson range to
within about 1 point at n = 65 and n = 129 (table above). For n under about 10 Wilson is a little narrow
at the edges; CP is the safer choice there. `interval_pct` rebuilds hits from a rate rounded to 3
decimals: exact for n under 1,000, off by one above (old all 5d: 932 instead of 933). Pre-existing, nit.

### Other checks on the patch

- The site's weekly hit rate table (`site/answer.js:77`) still counts `excess > 0` on every call, with no
  cost rule and no repeat rule, so the Track record page now shows two hit rates built two ways.
- `open_win_rate` (`scanner/tracker.py:212`, shown by `app.py:126`) still uses alpha > 0 on all rows.
- The site label "n = X graded" (`site/app.js:605`) and the Today line "over N graded calls"
  (`scripts/prerender.py:122`) now show the independent count under a name that means every graded call.
- Weekly snapshots (`data/snapshots/`) store the record without a rule version, so W53 and later are not
  comparable with W45 to W52.
- `test_bias_tracker.py::test_a_call_on_a_stock_that_stops_trading_is_still_graded` scales all of its bars
  by 0.1, so no loss happens inside the window; it tests "graded at all", not "loss counted".
- The 54% versus 60% gap check (below) confirms the paper xfail test fails for the reason it states.

## 2. Open findings 3 and 4: options (not changed)

### Finding 3: the paper book refunds a crash (`scanner/paper/sim.py:161`, `:100`)

An overnight open outside 0.45 to 2.2 times the last close is VOIDed and the cost basis comes back. A
missing bar (a stock that stops trading) is VOIDed the same way (`sim.py:156`). Replayed with the test's
bars (`scripts/second_read/gap.py`): open at 46 (a 54% gap) books -$1,027; open at 40 (a 60% gap) books $0;
stops trading after 3 sessions books $0. And an unadjusted 2-for-1 split (open 50.25, ratio 0.5, inside
the band) is booked today as a -$947 loss, so the band blocks real crashes but not the commonest split.

- Option A: VOID only on a confirmed split or halt (the `splits` and `halts` lists `settle` already takes);
  any other gap exits at the open as `gap_stop`; a missing bar exits at the last close. Effect: the 60% gap
  books -$1,141 (98,859 equity instead of 100,000); a stock that stops trading books its last close. A
  split missing from the list books a false loss until someone adds it.
- Option B: keep the ratio check, but book a flagged EXIT at the open instead of a refund, and reverse it
  only when a person confirms a split. Effect on the numbers: the same as A for every real crash; the
  difference is who must act (the reviewer reverses false losses instead of adding splits).
- Effect on today's numbers: none. There is no paper journal in `data/paper/` yet.
- Recommendation: A. It never shows a loss as zero, it uses data the code already accepts, and the
  ratio band does not catch 2-for-1 splits anyway.

### Finding 4: calls on stocks that stop trading are never graded (`scanner/tracker.py:158`)

Today 10 calls are past their 20d close and ungraded, on 3 names missing from the scan: PCRX (5 swing
Bullish, price near 36.4 for weeks), KPTI (4 short_term Bearish, 0.112 to 0.017 in 7 sessions), LVWR
(1 short_term Bullish). Counted once per bet: 1 swing, 2 short_term. Their price history is not in the
repo; the estimates below use the last close logged in `data/picks.csv`, so they are approximate.

- Option A: grade at the last real close, then hold flat (cash) against SPY for the rest of the window,
  and flag the row "stopped trading". Estimated effect: PCRX hit (+2.3 points), KPTI hit (+78.6 points),
  LVWR unknown. swing 20d 68/129 to 69/130 (53.1%, 44.5 to 61.4); short_term 20d 134/258 to 135/260 or
  136/260 (51.9% to 52.3%).
- Option B: count every due but ungraded call as a miss. Effect: swing 20d 68/130 (52.3%, 43.8 to 60.7);
  short_term 20d 134/260 (51.5%, 45.5 to 57.5).
- Note: here the bias runs both ways. KPTI's collapse was a Bearish win that the record leaves out.
- Recommendation: A, with B as the fallback when no last close exists (LVWR). B marks a correct Bearish
  call as wrong; A uses the price holders actually saw. Show the count of such rows on the Track record page.

## 3. Sentences that promise more than the numbers support (not changed)

| Where | Today | Plain replacement |
|---|---|---|
| `site/index.html:100` (from `scripts/prerender.py:122`) | "Swing, 20 trading days: 61.8% hit rate over 325 graded calls, average excess +3.82%" | "Swing, 20 trading days: 52.7% of 129 separate bets beat the S&P 500 after costs (95% range 44% to 61%, wider still because calls on one day move together); average excess +1.56% before costs." Same pattern for the other two lines. |
| `site/index.html:7`, `:13` | "ranks the most mispriced stocks" | "ranks stocks by a valuation score that compares them with sector peers" |
| `site/app.js:284`, `:328`; `README.md:3`, `:9` | "Every call is logged, then graded against the S&P 500 as its windows close, in public" / "grades its own calls" | "Every call is logged and graded against the S&P 500 when its window closes. Calls on stocks that stop trading are not graded yet (10 so far)." |
| `README.md:16` | "graded vs SPY once each ... window has closed. Until then a call is pending." | "...graded vs SPY once each window has closed, unless the stock stops trading; those calls stay ungraded for now." |
| `site/app.js:332` | "Each call is scored against the S&P 500 ... misses included." | "Calls are scored against the S&P 500 over 5, 20 and 60 trading days. Repeat calls count once, and calls on stocks that stop trading are not scored yet." |
| `site/app.js:605` | "n = X graded" | "n = X separate bets (Y graded calls)" |
| `site/app.js:613`, `:614`; `site/answer.js:77` | "Weekly hit rate" counting every excess above zero | "Weekly share of calls ahead of the S&P 500 before costs (repeats included)" |
| `site/app.js:617`; `site/v5.js:60` | "A Bullish call wins by beating the index" / "Hit rate is the share that beat the S&P 500" / "Graded count is calls with a finished window" | "A Bullish call counts as a hit if it beats the index by more than 0.3 point, a round trip's cost; a Bearish call if it lags by more than that. Graded count is separate bets." |
| `site/app.js:679` | "Calls ignore trading costs and taxes." | "Hit rates allow 0.3 point for a round trip; average excess returns are before costs and taxes." |
| `README.md:34` | "Calls made on the same day share market conditions, so the true range is wider." | add: "For swing 20d the range clustered by entry day is about 37% to 69%, against 44% to 61% shown." |

## Tests run here (stand-in runner, not pytest)

- Patched branch, 42 pandas-free modules: 405 passed, 15 failed, 1 xfailed, 56 skipped.
- Base de7fe80f with the two new pandas-free test files copied in: 400 passed, 20 failed, 1 xfailed, 56 skipped.
- The only difference: the 5 new tests (`test_bias.py` 4, `test_bias_backtest.py` 1) fail on base and pass
  on the patch. `tests/test_backtest_run.py` 40 of 40 pass on the patch.
- The 15 failures are the same on both and come from the stand-in (no pandas: `test_fundamentals_pacing` 5,
  `test_yahoo_crumb` 9; `test_netblock` 1 also fails under the stand-in). First:
  `tests/test_fundamentals_pacing.py::test_fundamentals_paces_every_yahoo_call`, TypeError from the pandas stub.
