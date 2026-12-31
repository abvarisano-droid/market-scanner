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
MARKETS = "nyse nasdaq tsx b3 lse xetra paris amsterdam madrid milan helsinki tokyo hkex shanghai nse asx krx"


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

    def test_krx(self):
        from data.calendars.audit import market, sessions

        for ticker in ("000001.KS", "000002.KQ"):
            self.assertEqual(market(ticker), "krx")
        with (ROOT / "krx.csv").open(encoding="utf-8", newline="") as f:
            rows = list(csv.DictReader(f))
        for row in rows:
            host = urlsplit(row["source"]).hostname
            if row["date"] == "2027-11-18":
                self.assertEqual(host, "m.ktv.go.kr")  # Exam date only
            else:
                self.assertTrue(host.endswith(".krx.co.kr"))
        self.assertEqual({r["date"]: r["closing_time"] for r in rows
                          if r["kind"] == "special_session"}, {
            "2026-11-19": "16:30", "2027-01-04": "15:30", "2027-11-18": "unknown",
        })
        calendars, early = sessions()
        self.assertFalse(early["krx"])
        for year, count in (("2026", 62), ("2027", 245)):
            self.assertEqual(sum(d.startswith(year) for d in calendars["krx"]), count)
        for day in ("2026-10-05", "2026-12-31", "2027-02-09", "2027-05-03",
                    "2027-07-19", "2027-12-27", "2027-12-31"):
            self.assertNotIn(day, calendars["krx"])
        for day in ("2026-12-30", "2027-06-07", "2027-11-18", "2027-12-30"):
            self.assertIn(day, calendars["krx"])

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
