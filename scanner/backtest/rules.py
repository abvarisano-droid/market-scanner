"""The rules that can be tested, each with its idea written down before any run.

A rule sees bars up to the decision close and returns the names to hold (see engine.py). It must be
repeatable, keep no state and use only ratios of prices and volumes. The engine hands it nothing else, but a
rule is trusted code: Python cannot stop it from opening a file or reading the full bars from a global or
the caller, and no check here would notice. So a person has to read every new rule before its result counts.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class Rule:
    name: str
    idea: str     # what it does
    why: str      # why it could be true
    kill: str     # the result that would end it
    decide: Callable
    params: dict


def above_average(days: int) -> Callable:
    """Hold every name whose close is above the mean of its last ``days`` closes, today's included."""
    def decide(day, history):
        return [t for t, rows in history.items()
                if len(rows) >= days and rows[-1][4] > sum(r[4] for r in rows[-days:]) / days]
    return decide


RULES = {r.name: r for r in (
    Rule("above-200-day-average",
         "Hold a name while its close is above its 200 day average, else hold cash.",
         "Long declines may give a warning in the trend. A well known, dull rule, here to exercise the tester.",
         "Its Sharpe ratio is not above SPY, the same names held throughout, and nearly all random rules.",
         above_average(200), {"days": 200}),
)}
