"""Offline checks of the research files. No scan or price download."""
import csv
import re
import unittest
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlsplit

from scanner import watchdog
from scanner.backtest import sessions
from scanner.paper import nyse_calendar

ROOT = Path(__file__).resolve().parents[1] / "data" / "calendars"
START, END = date(2026, 10, 1), date(2027, 12, 31)
MARKETS = "nyse nasdaq tsx b3 lse xetra paris amsterdam madrid milan helsinki tokyo hkex shanghai nse asx"


class ExchangeCalendars(unittest.TestCase):
    def test_files(self):
        self.assertEqual({p.stem for p in ROOT.glob("*.csv")}, set(MARKETS.split()))
        for path in ROOT.glob("*.csv"):
            with self.subTest(market=path.stem), path.open(encoding="utf-8", newline="") as f:
                rows = csv.reader(f, strict=True)
                self.assertEqual(next(rows), ["date", "kind", "closing_time", "source"])
                previous = START - timedelta(days=1)
                for day, kind, close, source in rows:
                    d = date.fromisoformat(day)
                    self.assertEqual(day, d.isoformat())
                    self.assertTrue(previous < d <= END and d.weekday() < 5, day)
                    previous = d
                    self.assertIn(kind, ("holiday", "early_close", "special_session"))
                    if kind == "holiday":
                        self.assertEqual(close, "")
                    else:
                        self.assertRegex(close, r"^(unknown|(?:[01]\d|2[0-3]):[0-5]\d)$")
                    url = urlsplit(source)
                    self.assertTrue(url.scheme == "https" and url.hostname and not re.search(r"\s", source))
                self.assertGreaterEqual(previous, START)

    def test_us(self):
        expected = {}
        backtest = set(sessions.between(START.isoformat(), END.isoformat()))
        for offset in range((END - START).days + 1):
            d = START + timedelta(days=offset)
            day = d.isoformat()
            opened = nyse_calendar.is_session(d)
            self.assertEqual(opened, watchdog.is_trading_day(d), day)
            self.assertEqual(opened, day in backtest, day)
            if d.weekday() < 5 and not opened:
                expected[day] = ("holiday", "")
            elif nyse_calendar.is_early_close(d):
                expected[day] = ("early_close", "13:00")
        for market in ("nyse", "nasdaq"):
            with (ROOT / f"{market}.csv").open(encoding="utf-8", newline="") as f:
                self.assertEqual({r["date"]: (r["kind"], r["closing_time"])
                                  for r in csv.DictReader(f)}, expected)
