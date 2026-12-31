"""Ten more invented paths for the independent check in scripts/audit_hold.py, which this file only imports.

Run python3 -m scripts.audit_hold_extra. Each path runs 80 nights through the real splitter and tracker with JSON round
trips. Truth is the simulator's own oracle on the clean path ("clean" or "win"); a feed fault never changes it. The
states are the simulator's: = agrees, X a published grade that differs, U could not be graded, H held, ? due without a
hold, . not due."""
import math

import pandas as pd

from scanner import data, tracker
from scripts import audit_hold as sim

D, DATES = sim.D, sim.DATES


def feed(case, n):
    """(ticker -> closes, SPY closes) for night n."""
    base = "win" if case == "nan_on_win" else "clean"
    s = sim.download(base, n)[base]
    spy = pd.Series(100., DATES[:D + n + 1])
    if case == "nan_exit":  # the 5 day exit close is missing on every night
        s = s.drop(DATES[D + 6], errors="ignore")
    elif case == "bad_exit_fixed" and n == 6:  # the exit arrives as 0 on its own night, right the next
        s.iloc[D + 6] = 0.
    elif case == "lag_one" and n >= 2:  # the stock's newest close always comes one night late
        s = s.iloc[:-1]
    elif case == "inf_interior" and n >= 10:  # one infinite close inside the 20 and 60 day windows
        s.iloc[D + 10] = float("inf")
    elif case == "bad_entry_forever" and n >= 1:
        s.iloc[D + 1] = -1.
    elif case == "short_history":  # only ever the newest 25 bars
        s = s.iloc[-25:]
    elif case == "renamed_back" and 4 <= n <= 8:  # a ticker change undone five nights later
        return {"OTHER": s}, spy
    elif case == "weekend_row" and n >= 3:  # a stray Saturday bar at a wild price
        sat = DATES[D + 2] + pd.Timedelta(days=(5 - DATES[D + 2].weekday()) % 7)
        s = pd.concat([s, pd.Series([1000.], [sat])]).sort_index()
    elif case == "spy_gap" and n == 7:  # SPY's download lacks one interior session the night after the 5 day exit
        spy = spy.drop(DATES[D + 3])
    elif case == "nan_on_win" and n >= 3:  # the same missing close, on a winner this time
        s.iloc[D + 3] = float("nan")
    return {case: s}, spy


CASES = ("nan_exit", "bad_exit_fixed", "lag_one", "inf_interior", "bad_entry_forever", "short_history",
         "renamed_back", "weekend_row", "spy_gap", "nan_on_win")


def truth(case, n, w):
    return sim.oracle("win" if case == "nan_on_win" else "clean", n, w)


def run(mod=tracker):
    led = pd.DataFrame([dict(date=DATES[D], ticker=t, call="Bullish", lens="mispricing", entry_rule="next_close",
                             entry=100., index="x") for t in CASES])
    states = {t: [] for t in CASES}
    prior = None
    for n in range(1, 81):
        bad, frames, spy = {}, {}, None
        for case in CASES:
            got, spy_c = feed(case, n)
            spy = spy_c if spy is None or len(spy_c) < len(spy) else spy
            for t, s in got.items():
                frames.update(data._split(s.to_frame("Close"), [t], bad, frames))
        # one SPY series per night: the gap night of spy_gap applies to every path, as a real download would
        rows = sim.saved(mod.evaluate(led, {t: f.Close for t, f in frames.items()}, spy, prior, bad_values=bad))
        prior = pd.DataFrame(rows)
        prior.attrs["date"] = str(spy.index[-1].date())
        for row in rows:
            case, out = row["ticker"], []
            for w in (5, 20, 60):
                want, got = truth(case, n, w), row[f"alpha_{w}d"]
                if want is None:
                    out.append("." if row[f"hit_{w}d"] is None else "X")
                elif got is not None:
                    out.append("=" if math.isclose(got, want, abs_tol=1e-10) and row[f"hit_{w}d"] == (want > .003) else "X")
                elif row[f"hit_{w}d"] is False:
                    out.append("M")
                elif row[f"ungradable_{w}d"]:
                    out.append("U")
                else:
                    out.append("H" if row[f"held_{w}d"] else "?")
            states[case].append("".join(out))
    print("case, final 5/20/60, due window-nights wrong / waiting without hold / held / ungradable")
    for t in CASES:
        log = "".join(states[t])
        print(t, states[t][-1], *(log.count(k) for k in "X?HU"))
    return states


if __name__ == "__main__":
    for module in (sim.version("d3be6242"), tracker):
        print(module.__name__)
        run(module)
