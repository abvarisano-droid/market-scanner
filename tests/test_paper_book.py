"""Paper book v2.0 (scanner.paper.book): all markets, long and short, live journal and rebuild. No network."""
import json
import socket
from datetime import date, datetime, timedelta, timezone

import pytest

from scanner.paper import book, journal, nyse_calendar


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def ts(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def flat_bars(start="2026-10-01", end="2027-02-26", price=100.0, changes=None):
    """Weekday bars, open = close = price, range 2 (so ATR14 = 2). changes: {date: (o, h, l, c)}."""
    out, d = [], date.fromisoformat(start)
    while d <= date.fromisoformat(end):
        if d.weekday() < 5:
            iso = d.isoformat()
            out.append((iso, *(changes or {}).get(iso, (price, price + 1, price - 1, price))))
        d += timedelta(days=1)
    return out


def pick(day, ticker, call="Bullish", lens="swing", score=None, confidence=None):
    if score is None and confidence is None:
        score = 90.0 if call == "Bullish" else 10.0
    return {"date": day, "ticker": ticker, "call": call, "lens": lens, "score": score,
            "confidence": confidence, "run_id": ""}


def pubs(picks, at=None):
    return {(p["date"], p["ticker"], p["lens"], p["run_id"]): ts(at or p["date"] + "T22:00:00") for p in picks}


def pay(r):
    return json.loads(r["payload"])


def run(picks, bars, nights, sessions=("2027-01-04", "2027-01-05", "2027-01-06"), pub=None):
    rows = []
    pub = pub or pubs(picks)
    for n in nights:
        day = n[:10]
        rows += book.night(rows, [p for p in picks if p["date"] <= day], pub, bars, ts(n), list(sessions))
    return rows


def of(rows, event, ticker=None):
    return [r for r in rows if r["event"] == event and (ticker is None or r["ticker"] == ticker)]


NIGHT1, LATE = "2027-01-04T23:00:00", "2027-01-20T23:00:00"


def test_decision_then_fill_and_time_exit_in_later_nights_only():
    picks = [pick("2027-01-04", "AAA")]
    first = run(picks, {"AAA": flat_bars()}, [NIGHT1])
    assert [r["event"] for r in first] == ["DECISION"]
    assert pay(first[0])["entry_session"] == "2027-01-05"
    rows = run(picks, {"AAA": flat_bars()}, [NIGHT1, LATE])
    fill, ex = of(rows, "FILL")[0], of(rows, "EXIT")[0]
    assert (pay(fill)["entry_price"], pay(fill)["atr"], pay(fill)["notional"]) == (100.0, 2.0, 2000.0)
    assert (pay(fill)["stop"], pay(fill)["target"]) == (97.0, 106.0)
    assert (pay(ex)["exit_session"], pay(ex)["reason"]) == ("2027-01-11", "time")


def test_short_stop_target_and_both_in_one_bar():
    # entry open 100, ATR 2: a short stops at 103 and takes profit at 94; 15 bps each side
    down = flat_bars(changes={"2027-01-06": (99, 99, 93, 95)})
    both = flat_bars(changes={"2027-01-06": (100, 104, 93, 100)})
    picks = [pick("2027-01-04", "DOWN", "Bearish"), pick("2027-01-04", "BOTH", "Bearish")]
    rows = run(picks, {"DOWN": down, "BOTH": both}, [NIGHT1, LATE])
    d, b = pay(of(rows, "EXIT", "DOWN")[0]), pay(of(rows, "EXIT", "BOTH")[0])
    assert (d["reason"], d["exit_price"], b["reason"], b["exit_price"]) == ("target", 94.0, "stop", 103.0)
    assert d["return"] == pytest.approx((100 * 0.9985 - 94 * 1.0015) / (100 * 0.9985))
    assert d["pnl"] > 0 > b["pnl"]


def test_gap_through_the_stop_fills_at_the_open():
    bars = flat_bars(changes={"2027-01-06": (90, 91, 89, 90)})
    ex = pay(of(run([pick("2027-01-04", "AAA")], {"AAA": bars}, [NIGHT1, LATE]), "EXIT")[0])
    assert (ex["reason"], ex["exit_price"]) == ("gap_stop", 90.0)


def test_changing_future_bars_changes_no_decision_and_no_fill_level():
    picks = [pick("2027-01-04", "AAA"), pick("2027-01-05", "BBB")]
    calm = {t: flat_bars() for t in ("AAA", "BBB")}
    wild = {t: flat_bars(changes={"2027-01-06": (500, 900, 1, 2), "2027-01-07": (1, 2, 1, 1)}) for t in calm}
    nights = [NIGHT1, "2027-01-05T23:00:00", "2027-01-06T12:00:00"]
    a, b = run(picks, calm, nights), run(picks, wild, nights)
    assert a == b and of(a, "DECISION")


def test_foreign_holiday_moves_the_entry_and_the_hold_counts_that_exchange():
    # Tokyo is closed 2027-01-11 (Coming of Age Day); NYSE is open
    picks = [pick("2027-01-08", "7203.T"), pick("2027-01-08", "AAA")]
    rows = run(picks, {"7203.T": flat_bars(), "AAA": flat_bars()}, ["2027-01-08T22:00:00", LATE],
               sessions=("2027-01-08",))
    assert pay(of(rows, "DECISION", "7203.T")[0])["entry_session"] == "2027-01-12"
    assert pay(of(rows, "DECISION", "AAA")[0])["entry_session"] == "2027-01-11"
    assert pay(of(rows, "EXIT", "7203.T")[0])["exit_session"] == "2027-01-18"


def test_published_after_an_open_waits_for_the_next_one():
    picks = [pick("2027-01-04", "AAA")]
    rows = run(picks, {}, ["2027-01-05T16:00:00"], pub=pubs(picks, "2027-01-05T15:00:00"))
    assert pay(of(rows, "DECISION")[0])["entry_session"] == "2027-01-06"


def test_double_run_adds_nothing():
    picks = [pick("2027-01-04", "AAA")]
    once = run(picks, {"AAA": flat_bars()}, [NIGHT1, LATE], sessions=("2027-01-04",))
    twice = run(picks, {"AAA": flat_bars()}, [NIGHT1, NIGHT1, LATE, LATE], sessions=("2027-01-04",))
    assert once == twice


def test_missed_night_is_a_named_gap_and_never_backdated():
    picks = [pick("2027-01-04", "AAA"), pick("2027-01-05", "BBB")]
    rows = run(picks, {}, ["2027-01-05T23:00:00"])
    gap = of(rows, "SKIP", "*")[0]
    assert pay(gap)["scan"] == "2027-01-04" and "not backdated" in pay(gap)["reason"]
    assert [r["ticker"] for r in of(rows, "DECISION")] == ["BBB"]
    late = run(picks[:1], {}, ["2027-01-05T15:00:00"])  # the night ran after the open
    assert not of(late, "DECISION") and "open had passed" in pay(of(late, "SKIP", "AAA")[0])["reason"]


def test_ten_strongest_one_per_ticker_conflicts_and_no_calendar():
    picks = [pick("2027-01-04", f"T{i:02d}", score=60.0 + i) for i in range(11)]
    picks += [pick("2027-01-04", "BOTH"), pick("2027-01-04", "BOTH", "Bearish", "short_term")]
    picks += [pick("2027-01-04", "000001.SZ", score=100.0)]
    picks += [pick("2027-01-04", "CONF", lens="mispricing", confidence=95.0)]
    rows = run(picks, {}, [NIGHT1])
    got = [r["ticker"] for r in of(rows, "DECISION")]
    assert got == ["CONF"] + [f"T{i:02d}" for i in range(10, 1, -1)]
    why = {r["ticker"]: pay(r)["reason"] for r in of(rows, "SKIP")}
    assert "opposite" in why["BOTH"] and "no calendar" in why["000001.SZ"] and "10" in why["T00"]
    again = run(picks + [pick("2027-01-05", "CONF")], {}, [NIGHT1, "2027-01-05T23:00:00"])
    assert "held" in pay([r for r in of(again, "SKIP", "CONF")][0])["reason"]


def test_missing_bar_is_no_trade_with_the_reason():
    bars = [b for b in flat_bars() if b[0] != "2027-01-05"]
    rows = run([pick("2027-01-04", "AAA")], {"AAA": bars}, [NIGHT1, LATE])
    assert not of(rows, "FILL") and "no bar" in pay(of(rows, "VOID")[0])["reason"]


def test_publication_later_than_planned_voids_the_entry():
    picks = [pick("2027-01-04", "AAA")]
    rows = run(picks, {}, [NIGHT1])
    rows += book.night(rows, picks, pubs(picks, "2027-01-05T18:00:00"), {"AAA": flat_bars()}, ts(LATE),
                       ["2027-01-04"])
    assert "published after" in pay(of(rows, "VOID")[0])["reason"]


def test_live_journal_is_sealed_append_only_and_the_window_is_computed(tmp_path):
    picks = [pick("2027-01-04", "AAA")]
    path = tmp_path / "journal.csv"
    fetched = []

    def fetch(tickers):
        fetched.append(tickers)
        return {t: flat_bars() for t in tickers}

    book.nightly(path, picks, pubs(picks), fetch, ts("2026-12-31T23:00:00"))
    genesis = journal.read(path)[0]
    assert genesis["event"] == "GENESIS" and pay(genesis)["rules_version"] == "2.0"
    assert pay(genesis)["sessions"] == nyse_calendar.sessions("2027-01-04", 20)
    book.nightly(path, picks, pubs(picks), fetch, ts(NIGHT1))
    before = path.read_text()
    book.nightly(path, picks, pubs(picks), fetch, ts(NIGHT1))
    assert path.read_text() == before
    book.nightly(path, picks, pubs(picks), fetch, ts(LATE))
    after = path.read_text()
    assert after.startswith(before) and journal.verify_file(path)["ok"]
    assert journal.compare_to_base_strict(before, after) == [] and fetched == [["AAA"], ["AAA"]]


def test_rebuild_is_marked_repeatable_offline_and_never_in_the_journal(tmp_path):
    picks = [pick("2026-12-01", "AAA"), pick("2026-12-02", "BBB", "Bearish")]
    bars = {t: flat_bars() for t in ("AAA", "BBB", "SPY")}
    s = book.rebuild(tmp_path, picks, pubs(picks), lambda tickers: bars, ts("2026-12-31T12:00:00"))
    first = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    book.rebuild(tmp_path, picks, pubs(picks), None, ts("2027-03-01T12:00:00"))  # offline, from the saved bars
    assert first == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert set(first) == {"trades.csv", "bars.csv.gz", "summary.json"}
    import csv
    rows = list(csv.DictReader((tmp_path / "trades.csv").open()))
    mark = "rebuilt afterwards on 2026-12-31, from calls published at the time"
    assert rows and all(r["mark"] == mark for r in rows)
    assert s["mark"] == mark and s["trades"] == 2 and s["shorts"] == 1
    assert len(s["sessions"]) == 40 and s["sessions"][-1] == "2026-12-30" and len(s["no_scan"]) == 38
    assert s["end_equity"] == pytest.approx(100000 - 2 * 2000 * 0.0030, abs=0.05)
