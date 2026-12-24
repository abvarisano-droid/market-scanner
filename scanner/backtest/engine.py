"""The simulator. Decide after the close of day t, fill at the open of the next session.

A rule is ``rule(day, history) -> tickers to hold``. ``history`` is {ticker: bars dated up to and including
day}, cut fresh for every call, as tuples, so there is no later bar in it to look at and nothing to change.

Sizing: each of the N names on the list owns one slot, 1/N of equity at the decision close. A name is
bought for one slot when the rule starts to want it, held without topping up or trimming while the rule
still wants it, and sold in full when it stops. What is not invested is cash and earns nothing. Sales fill
before buys at the same open. When cash is short every buy that day shrinks by the same share, so there
is no borrowing. Shares are fractional, because adjusted prices are not the prices that were on screen.

Costs: the dearer tier of scanner.paper.costs on both sides for every name. The cheap tier needs the
market cap on that day, which daily bars do not hold, and today's market cap would leak the future.

A name with no bar on a day cannot trade that day and is valued at its last close; the order is dropped
and the rule is asked again at the next close. Positions left at the end are valued at the last close. A name
stated as delisted is paid out in cash, at the stated price, on the day it left, whatever the rule wants.
"""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass

from scanner.backtest import config
from scanner.paper import costs


@dataclass
class Run:
    days: list
    equity: list
    cash: list
    invested: list   # share of equity in stocks at each close
    trades: list


def freeze(bars: dict) -> dict:
    return {t: tuple(tuple(r) for r in rows) for t, rows in bars.items()}


def visible(rows: tuple, n: int) -> tuple:
    """The first n bars. n counts the bars dated up to and including the decision day."""
    return rows[:n]


def _targets(rule, day, history, names):
    want = set(rule(day, history))
    if not want <= set(names):
        raise ValueError(f"rule asked for names not on the list: {', '.join(sorted(want - set(names)))}")
    return tuple(t for t in names if t in want)


def decide(bars: dict, names, days, rule) -> list:
    """What the rule wants to hold, decided at each close. Names without a bar yet are not shown to it."""
    dates = {t: [r[0] for r in bars[t]] for t in names}
    out = []
    for day in days:
        seen = {t: bisect_right(dates[t], day) for t in names}
        out.append(_targets(rule, day, {t: visible(bars[t], n) for t, n in seen.items() if n}, names))
    return out


class Market:
    """Opens and closes lined up with the sessions of one test period."""

    def __init__(self, bars: dict, names, days, delisted=None):
        """delisted is {ticker: (session it left, dollars a share paid out that day)}."""
        self.names, self.days = list(names), list(days)
        self.opens, self.marks, self.first, self.last, self.payout = {}, {}, {}, {}, {}
        for t in self.names:
            left, price = (delisted or {}).get(t, ("9999", None))
            i = bisect_left(self.days, left)
            if left in self.days[i:i + 1]:
                self.payout[t] = (i, price)
            self.last[t] = max(0, i - 1)  # decisions from here on cannot fill
            by_day = {r[0]: r for r in bars[t]}
            last = next((r[4] for r in reversed(bars[t]) if r[0] < self.days[0]), None)
            opens, marks = [], []
            for d in self.days:
                r = by_day.get(d)
                last = r[4] if r else last
                opens.append(r[1] if r else None)
                marks.append(last)
            self.opens[t], self.marks[t] = opens, marks
            # index of the first close at which the name has any bar; len(days) if it never has one
            self.first[t] = next((i for i, m in enumerate(marks) if m is not None), len(marks))


def execute(market: Market, targets, start: float = config.START_EQUITY, cost_multiple: float = 1) -> Run:
    """Trade a list of decisions, one per session. The decision of the last session never fills."""
    bps = costs.cost_bps(None, None) * cost_multiple
    days, slots = market.days, len(market.names)
    cash, held = float(start), {}
    run = Run(days, [cash], [cash], [0.0], [])

    def record(t, side, i, open_, price, shares):
        run.trades.append({"ticker": t, "side": side, "decided": days[i - 1], "filled": days[i], "open": open_,
                           "price": price, "shares": shares, "cost": abs(price - open_) * shares})

    for i in range(1, len(days)):
        want = targets[i - 1]
        for t in [t for t in held if t not in want]:
            o = market.opens[t][i]
            if o is None:
                continue
            price = costs.apply_cost(o, "sell", bps)
            shares = held.pop(t)
            cash += shares * price
            record(t, "sell", i, o, price, shares)
        buys = [t for t in want if t not in held and market.opens[t][i] is not None]
        if buys:
            slot = run.equity[-1] / slots
            notional = min(slot, cash / len(buys))
            if notional >= config.MIN_NOTIONAL:
                for t in buys:
                    o = market.opens[t][i]
                    price = costs.apply_cost(o, "buy", bps)
                    held[t] = notional / price
                    cash = max(0.0, cash - notional)
                    record(t, "buy", i, o, price, held[t])
        for t in [t for t in held if market.payout.get(t, (None,))[0] == i]:
            price, shares = market.payout[t][1], held.pop(t)
            cash += shares * price
            record(t, "delisted", i, price, price, shares)
        stocks = sum(n * market.marks[t][i] for t, n in held.items())
        run.equity.append(cash + stocks)
        run.cash.append(cash)
        run.invested.append(stocks / (cash + stocks))
    return run
