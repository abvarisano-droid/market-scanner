# Cash equity calendars

2026-10-01 through 2027-12-31 inclusive (`coverage.json`). All linked exchange pages and
CSV sources were read on 2026-12-31. The tracker loads these files (`scanner/calendars.py`).
Dates and HH:MM times are local. A holiday has no regular session and a blank time.
An early_close is still a session. Unknown times are literal `unknown`.
Use the normal market cutoff below, excluding after-hours trading. Where an auction
follows continuous trading, its final price may come later.

## Stored stocks and usual close

Distinct tickers in the scan table and pick ledger at 649b9b9b, then their union.
Unsuffixed tickers are grouped as US. The data cannot distinguish NYSE from Nasdaq.
The two US files cover the same group. Links give market hours or calendar details.

| Suffix | Exchange | Table | Picks | Union | Close | IANA zone |
|---|---|---:|---:|---:|---|---|
| none | [NYSE](https://www.nyse.com/markets/hours-calendars) / [Nasdaq](https://www.nasdaq.com/market-activity/stock-market-holiday-schedule) | 2236 | 684 | 2248 | 16:00 | America/New_York |
| .L | [London](https://docs.londonstockexchange.com/sites/default/files/documents/market_close_information_document_1.pdf) | 15 | 6 | 15 | 16:30 | Europe/London |
| .DE | [Xetra](https://www.cashmarket.deutsche-boerse.com/cash-en/trading/trading-calendar-and-trading-hours) | 14 | 5 | 14 | 17:30 | Europe/Berlin |
| .PA | [Euronext Paris](https://www.euronext.com/en/trading/trading-hours-holidays) | 14 | 4 | 14 | 17:30 | Europe/Paris |
| .T | [Tokyo](https://www.jpx.co.jp/english/equities/trading/domestic/01.html) | 14 | 6 | 14 | 15:30 | Asia/Tokyo |
| .HK | [HKEX](https://www.hkex.com.hk/services/trading-hours-and-severe-weather-arrangements/trading-hours/securities-market?sc_lang=en) | 12 | 7 | 12 | 16:00 | Asia/Hong_Kong |
| .AX | [ASX](https://www.asx.com.au/markets/market-resources/trading-hours-calendar/cash-market-trading-hours) | 12 | 2 | 12 | 16:00 | Australia/Sydney |
| .TO | [TSX](https://www.tsx.com/en/trading/calendars-and-trading-hours/trading-hours) | 12 | 3 | 12 | 16:00 | America/Toronto |
| .NS | [NSE India](https://betanseapi.nseindia.com/static/market-data/market-timings) | 10 | 7 | 10 | 15:30 | Asia/Kolkata |
| .SS | [Shanghai](https://english.sse.com.cn/start/trading/schedule/) | 8 | 4 | 8 | 15:00 | Asia/Shanghai |
| .SA | [B3](https://www.b3.com.br/pt_br/noticias/b3-ajusta-horarios-de-negociacao-de-acoes-e-derivativos-acompanhando-fim-do-horario-de-verao-nos-eua.htm) | 8 | 2 | 8 | 18:00 since Nov 3 | America/Sao_Paulo |
| .KS | [KRX](https://global.krx.co.kr/contents/GLB/06/0602/0602010201/GLB0602010201T1.jsp) | 8 | 6 | 8 | 15:30 | Asia/Seoul |
| .AS | [Euronext Amsterdam](https://www.euronext.com/en/trading/trading-hours-holidays) | 3 | 2 | 3 | 17:30 | Europe/Amsterdam |
| .MC | [BME Madrid](https://www.bolsasymercados.es/en/bme-exchange/trading-hours.html) | 3 | 0 | 3 | 17:30 | Europe/Madrid |
| .MI | [Milan](https://www.borsaitaliana.it/borsaitaliana/calendario-e-orari-di-negoziazione/calendario-borsa-orari-di-negoziazione.htm) | 3 | 0 | 3 | 17:30 | Europe/Rome |
| .HE | [Nasdaq Helsinki](https://www.nasdaq.com/european-market-activity/trading-hours?market=helsinki) | 1 | 0 | 1 | 18:30 | Europe/Helsinki |
| All | | 2373 | 738 | 2385 | | |

Python zoneinfo gives these 2027 transitions. New York and Toronto move from UTC-5
to UTC-4 on March 14 and back November 7. Europe adds an hour March 28 and returns
October 31 (standard offsets London +0, Helsinki +2, other European venues +1).
Sydney goes from +11 to +10 April 4 and back October 3. No other listed zone changes.

## Coverage limits

- [KRX's annual calendar](https://open.krx.co.kr/contents/MKD/01/0110/01100305/MKD01100305.jsp) did not return readable dates.
  Its [year-end notice](https://kind.krx.co.kr/external/2026/12/17/000119/20261216003059/99303.htm) alone is insufficient, so there is no KRX CSV.
- Euronext lists half days but its detailed times require client access.
  Xetra has yet to confirm any shorter hours for 2027-12-30.
  HKEX uses noon on half days before its randomized auction. London and Xetra
  times mark the closing process. [Madrid](https://www.bolsasymercados.es/dam/descargas/regulacion/renta-variable/sociedad-de-bolsas/instrucciones-operativas/2026/2026-148-io-horarios-24-y-31.pdf) quotes the 14:00 market close.
- B3 closed at [17:00 in October 2026](https://www.b3.com.br/pt_br/noticias/operacoes-8AA8D0CC9D71B1D8019D7B57B8B504AF.htm). Its 2027 seasonal switch dates
  are unknown. Ash Wednesday 2027 opens late and closes at 18:00.
- NSE replaces regular trading on 2027-10-29 with a Muhurat special_session.
  Its [2026-11-08 Sunday session](https://archives.nseindia.com/content/circulars/CMTR76941.pdf) is included in the audit only.
  Every CSV excludes weekends.

## Window audit

Run `python data/calendars/audit.py` against this commit. Count one window per
non-null ledger hit at each horizon, including repeat calls. Start after the
stored entry and finish on the nth local session. The 2026-12-29 scan has 1,821
five-day, 824 twenty-day and no completed sixty-day windows. Exclude 46 KRX
windows from calendar comparisons.

- Of 2,599 comparable windows, 115 (39 five-day, 76 twenty-day) cross a date
  where the US calendar used for repeat calls differs from local sessions.
  In 21 the US was open while the venue was closed, in 112 the reverse, with
  18 in both groups. The projected end differs in 100 (36 and 64).
- 1,206 span a local early close, including nine outside the US. The union
  with session mismatches is 1,321. None entered on a short day. Another 76
  calls entered December 24 (74 US, one ASX, one HKEX), all still pending.
- Grading counts stock bars. In the current daily chart data 2,578 sequences
  match, four differ and 17 lack charts. Older charts at 637347c1 (KPTI),
  477f5c41 (PCRX) and 9b90bb80 (LVWR) confirm four more matches. The other
  13 lack enough bars to check. BHARTIARTL.NS lacks November 8 in
  two windows. ACH has a gap December 7 to 14 affecting two. A missing bar
  alone cannot establish a calendar error or an incorrect grade.

NYSE and Nasdaq agree with the paper table, watchdog holidays and backtest
sessions for all 457 dates. Tracker entry time, watchdog and health use 16:00
instead of 13:00 ET on 2026-11-27, 2026-12-24 and 2027-11-26.
Kronos projects weekdays, so all 12 US weekday holidays in the CSV would
appear as sessions on its forecast axis. No scoring logic or history changed.
