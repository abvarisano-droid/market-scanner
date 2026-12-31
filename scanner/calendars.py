"""Exchange calendars from data/calendars/<market>.csv: which weekdays are sessions and when they close.

Each file lists holidays, early closes (local HH:MM or `unknown`) and special sessions. data/calendars/coverage.json
holds the first and last date each file covers. Inside that range a weekday is a session unless it is a holiday;
weekends never are. Outside it, and for an exchange with no file (Shenzhen, Bombay), nothing is known:
the caller holds the window and names the exchange, it never guesses.
"""
from __future__ import annotations

import csv
import json
from datetime import date
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "data" / "calendars"
# Yahoo ticker suffix ("" is a US listing) -> (calendar file, exchange name shown in a hold reason)
MARKETS = {
    "": ("nyse", "NYSE"), "TO": ("tsx", "TSX"), "SA": ("b3", "B3"), "L": ("lse", "London"), "DE": ("xetra", "Xetra"),
    "PA": ("paris", "Euronext Paris"), "AS": ("amsterdam", "Euronext Amsterdam"), "MC": ("madrid", "BME Madrid"),
    "MI": ("milan", "Milan"), "HE": ("helsinki", "Nasdaq Helsinki"), "T": ("tokyo", "Tokyo"), "HK": ("hkex", "HKEX"),
    "SS": ("shanghai", "Shanghai"), "NS": ("nse", "NSE India"), "AX": ("asx", "ASX"),
    "KS": ("krx", "KRX"), "KQ": ("krx", "KRX"), "SZ": (None, "Shenzhen"), "BO": (None, "BSE India"),
}


def suffix(ticker: str) -> str:
    return ticker.rsplit(".", 1)[1] if "." in ticker else ""


def name(sfx: str) -> str:
    return MARKETS.get(sfx, (None, f"the .{sfx} exchange"))[1]


@lru_cache(maxsize=None)
def coverage() -> dict[str, tuple[date, date]]:
    raw = json.loads((ROOT / "coverage.json").read_text())
    return {k: (date.fromisoformat(a), date.fromisoformat(b)) for k, (a, b) in raw.items()}


@lru_cache(maxsize=None)
def rows(stem: str) -> dict[date, tuple[str, str]]:
    with (ROOT / f"{stem}.csv").open(encoding="utf-8", newline="") as f:
        return {date.fromisoformat(r["date"]): (r["kind"], r["closing_time"]) for r in csv.DictReader(f)}


def stem(sfx: str) -> str | None:
    return MARKETS.get(sfx, (None,))[0]


def span(sfx: str) -> tuple[date, date] | None:
    """(first, last) date the exchange's file covers, or None when there is no file."""
    s = stem(sfx)
    return coverage().get(s) if s else None


def covers(sfx: str, d: date) -> bool:
    sp = span(sfx)
    return sp is not None and sp[0] <= d <= sp[1]


def is_session(sfx: str, d: date) -> bool:
    """A session of the exchange. Raises ValueError outside the file's range or with no file."""
    if not covers(sfx, d):
        raise ValueError(f"no {name(sfx)} calendar for {d.isoformat()}")
    return d.weekday() < 5 and rows(stem(sfx)).get(d, ("",))[0] != "holiday"


def close_override(sfx: str, d: date) -> str | None:
    """Local HH:MM (or 'unknown') for an early or special close of the exchange, else None."""
    if not covers(sfx, d):
        return None
    kind, close = rows(stem(sfx)).get(d, ("", ""))
    return close if kind in ("early_close", "special_session") else None


def early_close(sfx: str, d: date) -> str | None:
    return close_override(sfx, d) if d in early_closes(sfx) else None


def early_closes(sfx: str) -> set[date]:
    s = stem(sfx)
    return {d for d, (kind, _) in rows(s).items() if kind == "early_close"} if s else set()
