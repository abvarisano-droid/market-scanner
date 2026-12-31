# One question for Ashton

Each call is now timed by the calendar of the stock's own exchange (16 files in data/calendars), not by the
days other stocks happened to trade. No published grade, pick or stored history changes. Two things do change:
repeat calls are judged in the stock's own sessions, so a few foreign calls count as different bets, and Korean
stocks (no KRX calendar yet) are held, then published as could not be graded after 10 sessions.

| Window | Hit rate before (stored record, 2026-12-29) | Hit rate after |
|---|---|---|
| 5 days | 51.5% (526 of 1,021 bets) | 51.5% (527 of 1,023 bets) |
| 20 days | 52.8% (227 of 430) | 52.8% (227 of 430) |
| 60 days | none due yet | none due yet |

**Question:** may new Korean windows be published as "could not be graded" after 10 sessions until someone adds a
KRX calendar, instead of waiting without end? Yes or no.
