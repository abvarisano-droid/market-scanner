# Korea calendar replay

The last saved scan is December 29, 2026. All 2,290 calls use next-close entries. Its 2,645 published windows include 27 Korean five-day and 19 Korean twenty-day results. No additional Korean window is due by the cutoff. The stored scan, picks, charts and snapshots are unchanged.

| Comparison | Five sessions | Twenty sessions |
|---|---:|---:|
| December 29, before KRX | 527/1,023 (51.52%) | 227/430 (52.79%) |
| December 29, with KRX | 527/1,023 (51.52%) | 227/430 (52.79%) |
| December 30 proxy, before KRX | 527/1,024 (51.46%) | 229/435 (52.64%) |
| December 30 proxy, with KRX | 527/1,024 (51.46%) | 230/436 (52.75%) |

The older all-NYSE repeat rule gave 526/1,021 at five sessions. The starting branch already counts other markets locally. KRX changes which bullish 000270.KS five-day win counts. November 26 was open in Korea. After November 25 the fifth session was December 2, so the December 2 entry replaces December 4. Both won. No 60-session window has matured.

## Three additional grades in a simulated next scan

Run `python3 -m scripts.rollback_check --night 1 --out /tmp/next.json` in separate copies before and after the activation. Compare by signal date, ticker, lens and horizon. The two outputs preserve every previously published return, signed excess, hit and final reason. The proxy totals are 2,653 and 2,656. SPY is the rounded saved spark assigned to NYSE dates, extended flat one session from December 29. December 30 stock closes are present in the stored charts. The assumed SPY price is **not an observed December 30 close**. None of these results was written to the scanner.

| Signal | Stock and view | Side | Days | Entry date | Stock KRW | SPY USD | Exit date | Stock KRW | SPY USD | Signed excess | Result |
|---|---|---|---:|---|---:|---:|---|---:|---:|---:|---|
| 2026-11-30 | 000270.KS mispricing | Bullish | 20 | 2026-12-01 | 98,700 | 736.65 | 2026-12-30 | 108,700 | 736.27 | +10.1833% | Hit, counted |
| 2026-12-21 | 000270.KS mispricing | Bullish | 5 | 2026-12-22 | 107,000 | 728.70 | 2026-12-30 | 108,700 | 736.27 | +0.5499% | Hit, repeat |
| 2026-12-21 | 035420.KS swing | Bearish | 5 | 2026-12-22 | 155,800 | 728.70 | 2026-12-30 | 155,100 | 736.27 | +1.4881% | Hit, repeat |

The five sessions after December 22 were December 23, 24, 28, 29 and 30. The two repeat entries were two and three sessions after the preceding counted entries on December 18 and 17. The twenty-day entry was 21 sessions after November 2. Each signed excess clears the 0.3 percentage point cost.

## Saved chart revisions

`python3 -m scripts.audit_hold_history` checked 40 chart snapshots covering 30 distinct scan dates. It used the last ledger's entries and each snapshot's cutoff. Both versions found the same three temporary interior gaps in SNDK twenty-day windows and none in five-day windows. There were no interior-only gaps at the last cutoff. The last scan had 1,821 five-day and 827 twenty-day windows due, of which 1,821 and 824 were published. A chart cannot identify why a close is absent or establish an exact benchmark price.

For the comparison below, each revision supplies its own ledger and stored hits. Where older ledgers omit entry dates for graded calls, the December 29 ledger supplies the dates by signal, ticker and lens. This is a retrospective repeat check, not a reconstruction of what the site displayed then. Count each ticker and direction from its last retained entry. Only the Korean repeat clock switches from NYSE to KRX. A dash means no graded bets.

Both rates were identical before and after activation on each revision. Replaying only the Korean rows with each scan as prior, that revision's daily charts cut at its scan date and its SPY spark assigned to NYSE dates added no grades at those cutoffs.

| Scan date | Chart revision | Five days before and after | Twenty days before and after |
|---|---|---:|---:|
| 2026-10-30 | 584d6ca1 | - | - |
| 2026-10-30 | a0a2bd66 | - | - |
| 2026-11-02 | bf06aaf2 | - | - |
| 2026-11-03 | e1918ba1 | - | - |
| 2026-11-04 | 6bbc71e1 | - | - |
| 2026-11-04 | 6623457c | - | - |
| 2026-11-05 | 2a55de40 | - | - |
| 2026-11-05 | 7386aab6 | - | - |
| 2026-11-10 | 779dda04 | 72/137 (52.55%) | - |
| 2026-11-10 | 637347c1 | 72/137 (52.55%) | - |
| 2026-11-17 | 477f5c41 | 114/249 (45.78%) | - |
| 2026-11-18 | 3cbf90cd | 162/313 (51.76%) | - |
| 2026-11-19 | e589faa4 | 161/311 (51.77%) | - |
| 2026-11-23 | 1ee838c2 | 162/313 (51.76%) | - |
| 2026-11-24 | 28a52873 | 162/313 (51.76%) | - |
| 2026-11-30 | 33074a5f | 229/431 (53.13%) | 5/11 (45.45%) |
| 2026-11-30 | 2719ee92 | 229/431 (53.13%) | 5/11 (45.45%) |
| 2026-12-01 | 671d3b58 | 234/440 (53.18%) | 35/74 (47.30%) |
| 2026-12-02 | 500f7f2c | 249/473 (52.64%) | 72/131 (54.96%) |
| 2026-12-03 | f1800ac2 | 268/520 (51.54%) | 96/175 (54.86%) |
| 2026-12-04 | e95ea22b | 268/520 (51.54%) | 117/219 (53.42%) |
| 2026-12-07 | 1148d286 | 268/520 (51.54%) | 133/247 (53.85%) |
| 2026-12-08 | caba6c6e | 295/569 (51.85%) | 133/247 (53.85%) |
| 2026-12-11 | c5524e70 | 363/680 (53.38%) | 165/295 (55.93%) |
| 2026-12-14 | a8a49d32 | 376/700 (53.71%) | 165/295 (55.93%) |
| 2026-12-15 | e93f0b2e | 405/740 (54.73%) | 165/295 (55.93%) |
| 2026-12-16 | d8623136 | 433/784 (55.23%) | 166/298 (55.70%) |
| 2026-12-17 | a3dd84cd | 434/786 (55.22%) | 184/334 (55.09%) |
| 2026-12-18 | b6f5a909 | 434/786 (55.22%) | 193/358 (53.91%) |
| 2026-12-21 | 8b43fafc | 469/842 (55.70%) | 198/368 (53.80%) |
| 2026-12-21 | e97efae6 | 468/842 (55.58%) | 198/368 (53.80%) |
| 2026-12-21 | f8e74fa7 | 468/842 (55.58%) | 198/368 (53.80%) |
| 2026-12-22 | 1a7871fb | 469/844 (55.57%) | 204/376 (54.26%) |
| 2026-12-22 | 9b90bb80 | 490/882 (55.56%) | 204/376 (54.26%) |
| 2026-12-23 | 5dc1953b | 508/915 (55.52%) | 218/402 (54.23%) |
| 2026-12-23 | 40588ae3 | 508/914 (55.58%) | 218/402 (54.23%) |
| 2026-12-24 | 4c61f495 | 521/944 (55.19%) | 230/427 (53.86%) |
| 2026-12-28 | de7fe80f | 534/975 (54.77%) | 230/427 (53.86%) |
| 2026-12-28 | 3ed95c4c | 510/981 (51.99%) | 226/429 (52.68%) |
| 2026-12-29 | 4f09e666 | 527/1023 (51.52%) | 227/430 (52.79%) |

## Existing Korean grades

The results below are the saved hits and misses including repeats. The dates follow KRX sessions from the recorded entry. Prices are December 29 chart and spark proxies for inspection only. They are rounded, may include later adjustments and do not replace the original grading prices. November 26 uses the previous NYSE close.

| Signal | Stock | View | Side | Days | Entry | KRW | SPY USD | Exit | KRW | SPY date | SPY USD | Stored |
|---|---|---|---|---:|---|---:|---:|---|---:|---|---:|---|
| 2026-10-30 | 000660.KS | mispricing | Bullish | 5 | 2026-11-02 | 1,444,000 | 749.66 | 2026-11-09 | 1,114,400 | 2026-11-09 | 750.24 | Miss |
| 2026-10-30 | 000660.KS | mispricing | Bullish | 20 | 2026-11-02 | 1,444,000 | 749.66 | 2026-11-30 | 1,237,000 | 2026-11-30 | 730.54 | Miss |
| 2026-10-30 | 000270.KS | mispricing | Bullish | 5 | 2026-11-02 | 95,700 | 749.66 | 2026-11-09 | 97,000 | 2026-11-09 | 750.24 | Hit |
| 2026-10-30 | 000270.KS | mispricing | Bullish | 20 | 2026-11-02 | 95,700 | 749.66 | 2026-11-30 | 99,000 | 2026-11-30 | 730.54 | Hit |
| 2026-10-30 | 005930.KS | mispricing | Bullish | 5 | 2026-11-02 | 229,000 | 749.66 | 2026-11-09 | 189,900 | 2026-11-09 | 750.24 | Miss |
| 2026-10-30 | 005930.KS | mispricing | Bullish | 20 | 2026-11-02 | 229,000 | 749.66 | 2026-11-30 | 191,700 | 2026-11-30 | 730.54 | Miss |
| 2026-10-30 | 000270.KS | short term | Bearish | 5 | 2026-11-02 | 95,700 | 749.66 | 2026-11-09 | 97,000 | 2026-11-09 | 750.24 | Miss |
| 2026-10-30 | 000270.KS | short term | Bearish | 20 | 2026-11-02 | 95,700 | 749.66 | 2026-11-30 | 99,000 | 2026-11-30 | 730.54 | Miss |
| 2026-10-30 | 035420.KS | swing | Bearish | 5 | 2026-11-02 | 175,400 | 749.66 | 2026-11-09 | 187,100 | 2026-11-09 | 750.24 | Miss |
| 2026-10-30 | 035420.KS | swing | Bearish | 20 | 2026-11-02 | 175,400 | 749.66 | 2026-11-30 | 164,200 | 2026-11-30 | 730.54 | Hit |
| 2026-11-03 | 000270.KS | mispricing | Bullish | 5 | 2026-11-04 | 95,800 | 764.32 | 2026-11-11 | 94,600 | 2026-11-11 | 757.34 | Miss |
| 2026-11-03 | 000270.KS | mispricing | Bullish | 20 | 2026-11-04 | 95,800 | 764.32 | 2026-12-02 | 98,200 | 2026-12-02 | 736.46 | Hit |
| 2026-11-04 | 000270.KS | mispricing | Bullish | 5 | 2026-11-05 | 100,800 | 730.62 | 2026-11-12 | 93,600 | 2026-11-12 | 754.66 | Miss |
| 2026-11-04 | 000270.KS | mispricing | Bullish | 20 | 2026-11-05 | 100,800 | 730.62 | 2026-12-03 | 99,000 | 2026-12-03 | 736.78 | Miss |
| 2026-11-05 | 000270.KS | mispricing | Bullish | 5 | 2026-11-06 | 100,300 | 732.90 | 2026-11-13 | 94,600 | 2026-11-13 | 751.92 | Miss |
| 2026-11-05 | 000270.KS | mispricing | Bullish | 20 | 2026-11-06 | 100,300 | 732.90 | 2026-12-04 | 97,900 | 2026-12-04 | 725.71 | Miss |
| 2026-11-10 | 000270.KS | mispricing | Bullish | 5 | 2026-11-11 | 94,600 | 757.34 | 2026-11-18 | 92,200 | 2026-11-18 | 727.83 | Hit |
| 2026-11-10 | 000270.KS | mispricing | Bullish | 20 | 2026-11-11 | 94,600 | 757.34 | 2026-12-09 | 98,000 | 2026-12-09 | 722.39 | Hit |
| 2026-11-17 | 000270.KS | mispricing | Bullish | 5 | 2026-11-18 | 92,200 | 727.83 | 2026-11-25 | 96,000 | 2026-11-25 | 714.37 | Hit |
| 2026-11-17 | 000270.KS | mispricing | Bullish | 20 | 2026-11-18 | 92,200 | 727.83 | 2026-12-16 | 96,100 | 2026-12-16 | 693.89 | Hit |
| 2026-11-17 | 051910.KS | swing | Bearish | 5 | 2026-11-18 | 208,000 | 727.83 | 2026-11-25 | 207,000 | 2026-11-25 | 714.37 | Miss |
| 2026-11-17 | 051910.KS | swing | Bearish | 20 | 2026-11-18 | 208,000 | 727.83 | 2026-12-16 | 267,500 | 2026-12-16 | 693.89 | Miss |
| 2026-11-18 | 000270.KS | mispricing | Bullish | 5 | 2026-11-19 | 91,500 | 713.54 | 2026-11-26 | 93,700 | 2026-11-25 | 714.37 | Hit |
| 2026-11-18 | 000270.KS | mispricing | Bullish | 20 | 2026-11-19 | 91,500 | 713.54 | 2026-12-17 | 95,200 | 2026-12-17 | 716.80 | Hit |
| 2026-11-18 | 051910.KS | swing | Bearish | 5 | 2026-11-19 | 209,500 | 713.54 | 2026-11-26 | 208,500 | 2026-11-25 | 714.37 | Hit |
| 2026-11-18 | 051910.KS | swing | Bearish | 20 | 2026-11-19 | 209,500 | 713.54 | 2026-12-17 | 265,500 | 2026-12-17 | 716.80 | Miss |
| 2026-11-19 | 035420.KS | swing | Bearish | 5 | 2026-11-20 | 161,600 | 687.57 | 2026-11-27 | 163,400 | 2026-11-27 | 725.95 | Hit |
| 2026-11-19 | 035420.KS | swing | Bearish | 20 | 2026-11-20 | 161,600 | 687.57 | 2026-12-18 | 150,900 | 2026-12-18 | 727.39 | Hit |
| 2026-11-19 | 051910.KS | swing | Bearish | 5 | 2026-11-20 | 203,000 | 687.57 | 2026-11-27 | 220,500 | 2026-11-27 | 725.95 | Miss |
| 2026-11-19 | 051910.KS | swing | Bearish | 20 | 2026-11-20 | 203,000 | 687.57 | 2026-12-18 | 267,000 | 2026-12-18 | 727.39 | Miss |
| 2026-11-23 | 035420.KS | swing | Bearish | 5 | 2026-11-24 | 156,100 | 716.44 | 2026-12-01 | 164,600 | 2026-12-01 | 736.65 | Miss |
| 2026-11-23 | 035420.KS | swing | Bearish | 20 | 2026-11-24 | 156,100 | 716.44 | 2026-12-22 | 155,800 | 2026-12-22 | 728.70 | Hit |
| 2026-11-23 | 051910.KS | swing | Bearish | 5 | 2026-11-24 | 213,500 | 716.44 | 2026-12-01 | 225,000 | 2026-12-01 | 736.65 | Miss |
| 2026-11-23 | 051910.KS | swing | Bearish | 20 | 2026-11-24 | 213,500 | 716.44 | 2026-12-22 | 266,500 | 2026-12-22 | 728.70 | Miss |
| 2026-11-24 | 000270.KS | mispricing | Bullish | 5 | 2026-11-25 | 96,000 | 714.37 | 2026-12-02 | 98,200 | 2026-12-02 | 736.46 | Miss |
| 2026-11-24 | 000270.KS | mispricing | Bullish | 20 | 2026-11-25 | 96,000 | 714.37 | 2026-12-23 | 109,900 | 2026-12-23 | 734.44 | Hit |
| 2026-11-24 | 035420.KS | swing | Bearish | 5 | 2026-11-25 | 159,000 | 714.37 | 2026-12-02 | 166,200 | 2026-12-02 | 736.46 | Miss |
| 2026-11-24 | 035420.KS | swing | Bearish | 20 | 2026-11-25 | 159,000 | 714.37 | 2026-12-23 | 156,800 | 2026-12-23 | 734.44 | Hit |
| 2026-11-30 | 000270.KS | mispricing | Bullish | 5 | 2026-12-01 | 98,700 | 736.65 | 2026-12-08 | 100,500 | 2026-12-08 | 722.01 | Hit |
| 2026-12-01 | 000270.KS | mispricing | Bullish | 5 | 2026-12-02 | 98,200 | 736.46 | 2026-12-09 | 98,000 | 2026-12-09 | 722.39 | Hit |
| 2026-12-03 | 000270.KS | mispricing | Bullish | 5 | 2026-12-04 | 97,900 | 725.71 | 2026-12-11 | 97,400 | 2026-12-11 | 703.00 | Hit |
| 2026-12-04 | 000270.KS | mispricing | Bullish | 5 | 2026-12-07 | 100,000 | 718.80 | 2026-12-14 | 99,400 | 2026-12-14 | 695.16 | Hit |
| 2026-12-16 | 035420.KS | swing | Bearish | 5 | 2026-12-17 | 149,200 | 716.80 | 2026-12-24 | 158,500 | 2026-12-24 | 740.23 | Miss |
| 2026-12-17 | 000270.KS | mispricing | Bullish | 5 | 2026-12-18 | 96,300 | 727.39 | 2026-12-28 | 108,900 | 2026-12-28 | 738.58 | Hit |
| 2026-12-17 | 035420.KS | swing | Bearish | 5 | 2026-12-18 | 150,900 | 727.39 | 2026-12-28 | 154,600 | 2026-12-28 | 738.58 | Miss |
| 2026-12-18 | 035420.KS | swing | Bearish | 5 | 2026-12-21 | 156,600 | 731.48 | 2026-12-29 | 157,700 | 2026-12-29 | 736.27 | Miss |
