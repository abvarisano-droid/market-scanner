# Market Scanner

A daily scan of global stock indexes that ranks stocks by a valuation score that compares them with sector peers, ranks the strongest bullish and bearish price setups and explains each one in plain words. Every call is logged and graded against the S&P 500 when its window closes, at the last real close if the stock stops trading. One engine, one static website.

**Not investment advice.** Scores are mechanical rules on valuation, price and volume. They are not forecasts, and nothing here is a recommendation to trade. Data comes from Yahoo Finance and can be delayed or wrong.

## What it does
- **Universe:** the S&P 500, Nasdaq 100 and Dow (live from Wikipedia; each good list is saved to `data/universe/` and used when the live pull fails, and the 30-name built-in basket is a last resort that is always flagged in `universe_fallbacks`), the Russell 2000 (its real constituents, about 1,900 US stocks from the iShares IWM holdings file, not just the index level), plus 8 to 15 of the largest names from each of the other major indexes (see `scanner/universe.py`; this line is the one to update when the universe changes).
- **Daily pass:** every weekday after the close each stock in the universe goes through data checks, a valuation model and a handful of plain price rules, then the strongest bullish and bearish setups are ranked. Every call is logged and graded against the S&P 500 when its window closes. Calls on stocks that stop trading are graded at their last real close.
- **Three views of every stock:**
  - **Mispricing** (-100 to +100): valuation vs sector peers (P/E, EV/EBITDA, P/B, FCF yield), quality, the analyst consensus gap and stretch vs the recent move, with a plain "why". With an Anthropic key, Claude writes a thesis with catalysts and risks from the numbers and headlines.
  - **Short-term** (0 to 100): 20-day average, 5 and 10 day momentum, RSI, volume. Three plain reasons per name.
  - **Swing** (0 to 100): 50 and 200-day averages, their slope, 3-month strength vs the S&P 500, distance from the 52-week high.
- **Labels:** every call is **Bullish**, **Bearish** or **Neutral**. (Older logs used BUY/SELL/WATCH; those still load and map to the new names.)
- **Funnel:** universe, stocks with data, passed data checks (history, freshness, liquidity), scored, picks.
- **Track record:** every Bullish or Bearish call is logged, and graded vs SPY once each 5, 20 and 60 trading day window has closed. The site counts the calls that still wait for a grade more than 5 sessions after their 5 day window should have closed.

## Russell 2000 coverage
- **Constituents:** each scan downloads the iShares IWM holdings CSV (equities only; cash, futures, money market and non-US lines dropped; `BRK.B` becomes `BRK-B`) and caches it to `data/universe/russell2000.csv` with the file's as-of date. If the download fails or the file looks wrong (under 1,000 equities, or not a CSV), the committed cache is used and the old file is never overwritten.
- **When the download answers with a web page** (seen since 2026-10-31: the nightly pull never refreshed the cache, which stayed at the hand-saved 2026-10-29 file), the scan opens the IWM fund page once and asks for the file again, then gives up. The error names the HTTP status, content type and final URL. The client name stays honest (no browser disguise). Whether this fixes the pull from GitHub's runners is unverified until a nightly run.
- **Every cache fallback is flagged**, never silent: `universe_fallbacks` in `data/latest_scan.json` and `site/data/summary.json` (source, count, as-of date, reason, and `stale` when the cache is over 45 days old), a "Universe warning" line at the top of the report, a health warning (a GitHub `::warning::`) and a short note on Home and How it works.
- **Refresh by hand** (for example after a reconstitution, when the download is still refused): save the holdings CSV from the IWM fund page ("Detailed holdings and analytics", CSV), then `python scripts/refresh_russell.py --file IWM_holdings.csv --dry-run` to see what changes and run it again without `--dry-run` to write the cache. The file passes the same checks as a live pull (at least 1,000 US equities) or the old list stays. Commit `data/universe/russell2000.csv`.
- **First run:** until `data/universe/russell2000.csv` exists, the first successful nightly fetch creates and commits the cache. Until then the Russell 2000 is skipped with a warning, recorded as a dropped basket in the scan (`dropped_baskets`), and the site shows a short note on Home and How it works. An HTML response (not a CSV) is logged as such and treated as a failed pull.
- **Overlaps:** a stock in several indexes is scanned once and keeps every index tag. The funnel shows each index's counts (a stock in two indexes counts in both).
- **Filters unchanged:** 252 bars of history, fresh within 5 days, 20-day average dollar volume of at least $1M, sane values. Illiquid small caps drop out and show in the "dropped" counts. Fundamentals are fetched only for names that pass, to keep the run short.
- **Run time (estimate, unmeasured on live Yahoo):** about 2,600 tickers in batches of 250 (threaded, 60 s timeout per call, one retry, 25 minute total budget), then about 2,300 fundamentals calls with 16 workers. Expect 10 to 20 minutes nightly; the workflow stops at 45. A synthetic 2,100-stock offline scan runs in under 30 seconds, so the engine itself is not the bottleneck; Yahoo is.
- **Site data:** about 1KB per stock in `site/data/latest.json`, so roughly 2.5MB with the Russell 2000 (limit in tests is 3MB; the host serves it gzipped).

## How calls are graded
- **Calls are graded from the first close after the signal on a day when both the stock and the S&P 500 closed**, never the signal's own close. SPY uses the same entry day.
- **Windows are 5, 20 and 60 trading days** counted from that entry close.
- A Bullish call wins by beating SPY over the window, a Bearish call by lagging it, by more than a round trip's cost (0.3 point, 15 basis points a side; the excess returns shown are before costs). Neutral is never graded.
- **Stocks that stop trading:** after 10 sessions without a close, a call is graded at the stock's last real close, held flat to the end of the window, against SPY over the whole window. One night without a price never means stopped: when Yahoo sends nothing at all for a stock, its calls keep the grades they have and get no new one until 3 complete scans in a row had no price for it (`STOPPED_SCANS` in `scanner/tracker.py`; the ledger counts them in `silent_scans`, a price resets it, an incomplete scan or a second run for the same date leaves it). When Yahoo no longer knows the stock, the last close comes from the previous scan's ledger, or else from the closes logged in `data/picks.csv` (the call then waits until 10 sessions after its window). If the log has no close for the normal entry day, the first later one is the entry and the grade is marked `late_entry`, because it leaves out the move before that day. Only when no close after the signal is known does the call count as a miss, with no return, so it is in the hit rate but not in the average excess.
- **Incomplete scans:** the scan counts the tickers it asked prices for, got and was refused (`fetch.prices` in `data/latest_scan.json`; a called stock that arrives in the second download was not refused). When more than 5 percent are refused (`MAX_REFUSED_SHARE` in `scanner/pipeline.py`; past scans lost 0.2 to 1.3 percent) the scan carries `incomplete` with a plain note, shown on the site and in `site/data/watchdog.json`. On such a night a call whose stock has no price keeps its published grades and gets no new one, and a called stock that was refused keeps its last chart. Older scan files have no counts and are never marked.
- **Rule version:** `RULE_VERSION` and `RULE_DATE` in `scanner/record.py`. The Track record page prints the date with the old and the new swing figure; weekly snapshots from version 2 on carry `rule_version`, older ones have none.
- **Still noise:** until the log covers 60 trading days (the longest grading window, per the approved backlog item; it was 21 before) the whole record is labeled "still noise", and the Track record page shows progress as "day N of 60".
- **Hit rate with n and a range:** each lens card on the Track record page shows the hit rate versus SPY, n and a 95 percent Wilson interval (`scanner/record.py`). n counts each bet once: a repeat call on the same ticker and direction whose entry falls inside the window of a call already counted is left out (`n_all` in the scorecard keeps every graded call). Calls made on the same day share market conditions and move together, so the true range is wider than the one shown, and with this little history it is too early to tell skill from luck. The site rebuilds every figure from the ledger's excess returns at export time (`scripts/export_site.py`), so the weekly hit rate, the lens report card and the open-call rate (`open_win_rate`, repeats judged over the 60 day window) use the same cost and repeat rule as the main record.
- **Append-only log:** every row of `data/picks.csv` ends with a `chain` value (sha256 of the previous chain value plus the row's raw fields, `scanner/calllog.py`). `python scripts/check_call_log.py` fails if any past row is edited, removed or reordered; with `--base origin/main --strict` (CI) it also fails if any published row differs from the published version or is missing, even when the chain was recomputed. The daily scan runs it without `--strict` against its own last commit (`--base HEAD`), so only the newest date's rows may be rewritten there, by the same run. Later runs never replace an earlier run's rows (the `run_id` rule); only the same run may rewrite its own rows for the newest date. CI (`.github/workflows/ci.yml`) runs the check and the tests on every pull request and push to main, and the daily scan runs it before committing.
- **Weekly snapshots:** `scripts/snapshot_record.py` writes `data/snapshots/<year>-W<week>.json` once per ISO week (settled row count, chain head, the per-lens record). The check fails if a snapshot's head no longer matches the log.
- Rows logged before this rule (blank `entry_rule` in `data/picks.csv`) keep their original same-day entry, so history is not rewritten.

## What it looks like
![Market Scanner hero at 390px wide](docs/hero-390.png)

Live site: https://abvarisano-droid.github.io/market-scanner/ (after Pages is enabled)

## Run it
```bash
pip install -r requirements.txt pytest
python run_scan.py                  # full scan, writes reports/<date>.md and data/latest_scan.json
python run_scan.py --max 150        # quick test run
python scripts/export_site.py       # data/latest_scan.json -> site/data/latest.json and track.json
python scripts/export_site.py --sample   # regenerate the labeled sample data (synthetic, no network)
streamlit run app.py                # optional analyst dashboard
python -m pytest -q                 # offline tests, no network
bash scripts/verify.sh              # all checks in a scrubbed env, network blocked, tree must stay clean
```
`ANTHROPIC_API_KEY` is optional. In GitHub Actions it is read from the repo secret `MARKET_TEAM_ANTHROPIC_API_KEY` (Settings, Secrets and variables, Actions) and only the scan step sees it. No other secrets are needed.

## The website
`site/` is plain static files (`index.html`, `style.css`, `app.js`, `data/*.json`) with no build step. Tabs: Mispricing, Short-term, Swing, plus a ticker lookup, the Long-term tab and the public track record (in the main nav, with its sample size and "still noise" state).

- **Vercel:** import the repo, set the output directory to `site`, no build command.
- **GitHub Pages:** publish the `site/` folder (Pages action, or a `gh-pages` branch from it).
- Preview locally: `python -m http.server -d site 8000`.

The committed `site/data/` comes from the latest real daily scan. Only `python scripts/export_site.py --sample` writes synthetic data, and that output carries a "Sample data" banner.

### Stock page chart
Every called ticker (the ones in `data/picks.csv`) gets a chart on its stock page (`#/stock/<TICKER>`) and in Lookup: three years of candles (weekly, then daily for the last six months), with toggles for Candlesticks or Line, Volume, 50-day SMA, 200-day SMA, Bollinger Bands (20, 2), RSI (14), MACD (12, 26, 9), 52-week range reference lines, the volatility cone (plus and minus one sigma) and Next earnings when Yahoo publishes a date. Toggle state lives in the URL hash (`?on=...&view=line`), not in storage. A Fundamentals card (forward and trailing P/E, EV/EBITDA, analyst consensus gap, sector, market cap) sits under it.

Kronos model range (2026-11-02, `docs/kronos-range.md`): under the chart, a static fan from the open-source Kronos-small model (pinned commit and weights in `kronos/MANIFEST.json`, safetensors only, network cut while it runs) over the next 20 trading days, refreshed nightly by the `kronos-forecast` and `kronos-commit` jobs in `daily-scan.yml` for up to 36 pages, with a walk-forward count of how often its next-day 10th to 90th band held over the last 20 trading days (`data/kronos_log.csv`, append-only). A model range, not a prediction. Not investment advice.

- Data: the nightly scan fetches 3 years of daily OHLCV for the called tickers only (one extra batched download of about 70 names plus one calendar lookup each, about 20 seconds) and writes `data/charts.json` (`scanner/charts.py`). The export writes one file per ticker to `site/data/charts/<TICKER>.json` (a ticker that is a Windows reserved device name, such as CON, is saved with a trailing underscore on the file name, `CON_.json`; see `scanner/tickerfile.py`) (about 20KB, 7KB gzipped). Refresh by hand with `python scripts/build_charts.py` then `python scripts/export_site.py`.
- Volatility cone: an illustration from the stock's own past volatility, not a forecast. It is centered on no change (zero drift) so it never reads as an expected return or price level. The +1σ and -1σ edges are one standard deviation of yearly moves (daily log return standard deviation times the square root of 252). Paths are drawn as close times exp(plus or minus sigma times the square root of t). `python scripts/build_charts.py --refan` recomputes it offline from the stored sigma.
- Indicators are computed in the browser from the daily closes (`site/indicators.js`), checked against a pandas reference in `tests/test_charts.py`.
- `docs/stock-chart-hero.png` is a 1600x900 capture of a stock page for the personal site.

## Automation
`.github/workflows/daily-scan.yml` runs every weekday after the US close: scan, export site data, run tests, then commit `reports/`, `data/picks.csv`, `data/latest_scan.json`, `data/charts.json` and `site/data/` (contents: write, no force push). `.github/workflows/pages.yml` redeploys `site/` to GitHub Pages on each push that touches `site/` and after each successful Daily scan or weekly SEC refresh.

## Scan watchdog
`.github/workflows/scan-watchdog.yml` runs at 13:07 UTC Monday to Saturday (and on demand). `scanner/watchdog.py` reads the repo's own git log for "Daily scan YYYY-MM-DD" commits and flags any US trading weekday in the last 10 days with no scan by 12:00 UTC the next calendar day (weekends and US market holidays are skipped; days before the first scan are ignored). It writes `site/data/watchdog.json` as `{checked_at, missed, status, market_date, last_scan, catch_up}`: the site footer shows "Scan missed on DATE" when `missed` is not empty, `status` is `ok` or `missed`, `market_date` is the newest US session that has closed and `last_scan` the newest scan commit. When that session has no scan, `catch_up` is true and the job asks GitHub to run the daily scan again (`gh workflow run daily-scan.yml --ref main -f force=false`, repo token only). A missed day also fails the job so GitHub emails the owner. No secret and no network beyond the checkout and that one request.
Follow-up (outside this repo): the Brain reads `site/data/watchdog.json` and raises the flag on its status board.

## Late starts, re-runs and catch-up
GitHub starts scheduled jobs late on busy days (the Friday 2026-10-30 scan started at 00:58 UTC Saturday, three and a half hours late). The pipeline does not care when it runs:
- **As-of is the market date.** The scan's date is SPY's last bar, capped at the newest New York session whose 16:00 close has passed (`watchdog.market_date`, daylight saving handled). Every price series is cut at that date before scoring, so an Asian market's partial next-day bar (already there after midnight UTC) or a partial bar during US trading hours is never used. Before this, the date was the newest bar across all markets, so a late Monday scan could be labelled Tuesday.
- **Commit titles use that date**, not the run date, so the watchdog and the gate below see the right day.
- **Idempotent.** If another run already logged calls for the same as-of date, nothing is added to `data/picks.csv` (before, a same-day re-run could append the calls the first run did not make).
- **Backup and catch-up.** The daily scan has a second cron (03:47 UTC Tuesday to Saturday) and a `gate` job: scheduled starts and the watchdog's catch-up request run only when the newest closed session has no scan commit (`python -m scanner.watchdog --need-scan`). A manual run from the Actions tab is forced by default.
- **Honest limit:** a catch-up the next morning still scores prices only through the as-of close, but headlines and Yahoo fundamentals (analyst targets, P/E) are fetched at run time.

## AI thesis cost
With `MARKET_TEAM_ANTHROPIC_API_KEY` set, each mispricing pick (12 high plus 6 low, so 18 a night) gets one short Claude call (`scanner/news_ai.py`): `claude-sonnet-5-5`, effort `low`, `max_tokens` 2000, a JSON schema for the reply, and the server-side refusal fallback. Every run appends its token counts and estimated cost to `data/ai_usage.json` (calls, ok, skipped, errors by kind, tokens, `cost_usd`; never any key value). An auth, permission or model-not-found error stops further calls for that run.
- **Expected cost (estimate, not yet measured on a live run):** about 600 to 900 input tokens and 200 to 400 output tokens per call, so about $0.004 to $0.006 a call, $0.07 to $0.11 a run and $1.50 to $2.50 a month at 22 runs. Prompt caching does not help here: the fixed instructions are about 200 tokens, under the 512 token minimum.
- **Cap (on by default, $0.50 a run):** `AI_RUN_COST_CAP_USD` can only lower it; a higher, zero, negative or invalid value falls back to 0.50. Before each call the worst case is held (the request's estimated input tokens plus 2000 output tokens, at the dearest price row, since a refusal fallback can be served by a dearer model). If the held amount would pass the cap, the call is skipped (`skipped` +1, `stopped` "cost cap reached") and the rules model writes the rest. After the call the hold is swapped for the actual cost. `data/ai_usage.json` records `cap_usd`, `stopped` and `cap_enabled: true`. That is about 5 times the expected run cost and $11 a month at worst, well inside a $140 monthly Claude budget shared across products.
- **Model:** default `claude-haiku-5-5`. The repo variable `SCANNER_MODEL` (passed through `env:` only) can name another model, but only one with a price row in `PRICES` (`claude-haiku-5-5`, `claude-sonnet-5-5`, `claude-opus-5-5`); any other name means no AI that run (`stopped` "unknown model") and the scan carries on with the rules model.

## Layout
`scanner/` engine: `data.py` (yfinance), `universe.py`, `valuation.py` (mispricing), `technical.py` (short-term and swing rules), `news_ai.py`, `tracker.py` (ledger and grading), `labels.py`, `charts.py` (stock page candles and volatility cone), `pipeline.py`. `scripts/export_site.py` feeds `site/`.

## Backtester (research only)
`scanner/backtest/` tests one simple rule on past daily prices and says how little that proves. No broker, no orders, no AI calls; the scan and the site do not use it.
```bash
python -m scanner.backtest.made_up --names data/backtest/names-made-up.txt --from 2008-01-02 --to 2026-12-22 --out data/cache/backtest/made-up.json
python -m scanner.backtest.run --rule above-200-day-average --names data/backtest/names-made-up.txt --from 2010-01-04 --to 2026-12-22 \
  --bars data/cache/backtest/made-up.json --log data/backtest/example/trials.csv   # made-up runs get their own log
```
- Volume rules cannot be tried on the made-up bars, whose volume is constant.
- **Rules** live in `rules.py`, each with its idea written down. A rule gets a fresh copy of the bars up to the decision close, fills at the next open and pays 15 basis points a side. Every run replays the rule with the future deleted and stops if any decision changes.
- **Adding a rule: it is trusted code, and a person has to read it.** The checks only see a rule's answers. They cannot see a rule that takes tomorrow's prices from a file, a global or the code that called it; such a rule passes them all. A yearly Sharpe ratio above 4 is flagged "look for a mistake", but a smaller cheat is not.
- **Data** is a file of split and dividend adjusted daily bars (`--bars`, format in `source.py`). `--yahoo` allows a download into the git-ignored cache, but Yahoo's terms bar automated collection without permission, so it is off by default. Gaps are listed, never filled. An overnight move outside 0.45 to 2.2 times the last close is refused as a split that was not adjusted; a smaller one, such as 3 for 2, is not caught. Keep a company that left the exchange with `--delisted TICKER:DATE:PRICE` (first session without it, dollars a share its holders got).
- **Final period:** days from 2022-01-01 on are locked. `--open-final` opens them once per rule, also under a new name; a second look is refused, and each opening raises the bar for the next rule. An edited rule or another log file can still get round this, so a report on a new log says so.
- **Trial log:** `data/backtest/trials.csv` starts empty, with only the date of the lock, until there is a licensed price source. It is append-only and sealed. The idea goes in before the run and every run counts, failed ones too. Anyone can edit the file and seal it again, and only the copy on main shows that: commit it after each run and compare with `python scripts/check_trial_log.py --base origin/main`.
- **Verdicts:** "no evidence", "weak evidence" or "passed every test here". A rule must beat SPY and the same names held throughout, also at twice the cost, and nearly all of 2,000 random rules that trade about as often, with at least 30 finished trades in each period. The allowance for luck is 0.05/(k(k+1)) at look k, so all looks together are allowed 5 percent, as far as the random test is accurate, and it has measured a little above that; from the tenth look on 2,000 random rules are too few to pass and `RANDOM_COUNT` has to go up. A small real edge can be missed (the report says how small), and survivorship bias remains in every result. `scripts/backtest_false_alarms.py` measures how often luck passes the random test, and `scripts/backtest_power.py` how often a planted edge is found. The random test moves pieces of about 60 sessions, a length picked by comparing power on made-up bars; with 199 random rules and a 5 percent limit, luck passed it 5.9 percent of the time (71 of 1200) when rules stayed in or out for spells of 20 sessions and 6.2 percent with spells of 100, and longer spells were not measured.

## Long-term tab (SEC 10-K)
`site/data/longterm.json` holds, for the S&P 500, 10-year revenue CAGR, operating margin and its 5-year change, FCF margin, an ROIC proxy, 2-year share count change, debt to EBITDA, and FCF yield and EV/EBITDA from the last scan price. Every figure links to the SEC filing folder it came from. Six mechanical yes/no checks give a count; no buy or sell language, "Not investment advice" on the tab. Logic is in `scanner/longterm.py` (10-K facts only, tag fallbacks, latest filing wins per period).
```bash
SEC_USER_AGENT="<name and contact email>" python scripts/fetch_sec.py   # cache raw JSON in data/cache/sec (git-ignored), max 8 req/s
python scripts/build_longterm.py                                         # writes site/data/longterm.json
```
Names with no usable 10-K facts (some banks, insurers, and a few with unusual tagging) show n/a rather than a guess. The SEC User-Agent is never stored in the repo.

`.github/workflows/sec-refresh.yml` refreshes this weekly (Sundays 11:23 UTC, or run it by hand). Set the repo Variable `SEC_USER_AGENT` (Settings, Secrets and variables, Actions, Variables) to something like `MarketScanner your-email`; if it is unset the job exits with a notice. Raw SEC JSON is cached with `actions/cache` and files older than 25 days are refetched (`SEC_MAX_AGE_DAYS`), at no more than 8 requests a second. It commits `site/data/longterm.json`.
