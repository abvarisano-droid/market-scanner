"""Paper book v2.0 (scanner.paper.book): all markets, long and short, live journal and rebuild. No network."""
import hashlib
import json
import socket
from datetime import date, datetime, timedelta, timezone

import pytest

from scanner import calllog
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


def with_volume(bars, volume):
    return [(*b, volume) for b in bars]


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
    rows = run(picks, {"DOWN": with_volume(down, 1_000_000), "BOTH": with_volume(both, 1_000_000)}, [NIGHT1, LATE])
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


def test_ten_take_turns_between_views_one_per_ticker_conflicts_and_no_calendar():
    picks = [pick("2027-01-04", f"S{i}", score=90.0) for i in range(8)]
    picks += [pick("2027-01-04", f"Q{i}", lens="short_term", score=70.0) for i in range(8)]
    picks += [pick("2027-01-04", "CONF", lens="mispricing", confidence=55.0)]
    picks += [pick("2027-01-04", "BOTH"), pick("2027-01-04", "BOTH", "Bearish", "short_term")]
    picks += [pick("2027-01-04", "000001.SZ", score=100.0)]
    rows = run(picks, {}, [NIGHT1])
    got = [(pay(r)["lens"], r["ticker"]) for r in of(rows, "DECISION")]
    assert [v for v, _ in got] == ["mispricing"] + ["swing", "short_term"] * 4 + ["swing"]

    def by_hash(names, view):  # equal strength: sha256 of date|ticker|view|v2.0, lowest first
        return sorted(names, key=lambda t: hashlib.sha256(f"2027-01-04|{t}|{view}|v2.0".encode()).hexdigest())

    assert [t for v, t in got if v == "swing"] == by_hash([f"S{i}" for i in range(8)], "swing")[:5]
    assert [t for v, t in got if v == "short_term"] == by_hash([f"Q{i}" for i in range(8)], "short_term")[:4]
    why = {r["ticker"]: pay(r)["reason"] for r in of(rows, "SKIP")}
    assert "opposite" in why["BOTH"] and "no calendar" in why["000001.SZ"]
    again = run(picks + [pick("2027-01-05", "CONF")], {}, [NIGHT1, "2027-01-05T23:00:00"])
    assert "held" in pay(of(again, "SKIP", "CONF")[0])["reason"]


def test_us_shorts_need_price_and_dollar_volume_and_buys_do_not():
    picks = [pick("2027-01-04", t, "Bearish") for t in ("PENNY", "THIN", "BIG", "NOBARS", "0005.HK")]
    picks += [pick("2027-01-04", "PENNYBUY")]
    cheap, deep = with_volume(flat_bars(price=4.99), 10_000_000), with_volume(flat_bars(), 200_000)
    bars = {"PENNY": cheap, "PENNYBUY": cheap, "THIN": with_volume(flat_bars(), 199_999), "BIG": deep}
    rows = book.night([], picks, pubs(picks), bars, ts(NIGHT1), ["2027-01-04"])
    assert sorted(r["ticker"] for r in of(rows, "DECISION")) == ["0005.HK", "BIG", "PENNYBUY"]
    why = {r["ticker"]: pay(r)["reason"] for r in of(rows, "SKIP")}
    assert "under 5 dollars" in why["PENNY"] and "20 million" in why["THIN"] and "short refused" in why["NOBARS"]


def test_a_position_stays_when_prices_stop_and_closes_after_ten_sessions():
    bars = [b for b in flat_bars(changes={"2027-01-05": (100, 101, 99, 101)}) if b[0] <= "2027-01-05"]
    picks = [pick("2027-01-04", "AAA")]
    early = run(picks, {"AAA": bars}, [NIGHT1, "2027-01-15T23:00:00"])
    assert of(early, "FILL") and not of(early, "EXIT") and not of(early, "VOID")
    ex = pay(of(run(picks, {"AAA": bars}, [NIGHT1, "2027-01-25T23:00:00"]), "EXIT")[0])
    # sessions without a bar: 01-06 on, NYSE closed 01-18, so the tenth is 01-20
    assert (ex["reason"], ex["exit_price"], ex["exit_session"]) == ("price stopped", 101.0, "2027-01-20")
    none = run(picks, {"AAA": bars}, [NIGHT1, "2027-01-06T23:00:00"])  # the feed then drops the stock altogether
    none += book.night(none, picks, pubs(picks), {}, ts("2027-01-25T23:00:00"), ["2027-01-04"])
    assert (pay(of(none, "EXIT")[0])["reason"], of(none, "VOID")) == ("price stopped", [])


def test_a_missing_last_session_leaves_at_the_next_open_and_a_split_size_gap_is_flagged():
    bars = [b for b in flat_bars(changes={"2027-01-12": (102, 103, 101, 102)}) if b[0] != "2027-01-11"]
    ex = pay(of(run([pick("2027-01-04", "AAA")], {"AAA": bars}, [NIGHT1, LATE]), "EXIT")[0])
    assert (ex["reason"], ex["exit_session"], ex["exit_price"]) == ("time", "2027-01-12", 102)
    split = flat_bars(changes={"2027-01-06": (40, 41, 39, 40)})
    ex = pay(of(run([pick("2027-01-04", "AAA")], {"AAA": split}, [NIGHT1, LATE]), "EXIT")[0])
    assert ex["split_suspected"] is True
    at_entry = flat_bars(changes={"2027-01-05": (40, 41, 39, 40)})
    rows = run([pick("2027-01-04", "AAA")], {"AAA": at_entry}, [NIGHT1, LATE])
    assert not of(rows, "FILL") and "split suspected" in pay(of(rows, "VOID")[0])["reason"]


def test_a_late_run_writes_the_trade_as_missed_without_a_substitute():
    picks = [pick("2027-01-04", f"S{i:02d}") for i in range(12)]
    rows = run(picks, {}, ["2027-01-05T15:00:00"])  # NYSE opened 14:30 UTC, but publication was the evening before
    assert not of(rows, "DECISION")
    assert sum(pay(r)["reason"].startswith("missed") for r in of(rows, "SKIP")) == 10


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
    assert journal.compare_to_base_strict(before, after) == [] and fetched[-1] == ["AAA", "SPY"]


def test_rebuild_is_marked_repeatable_offline_and_never_in_the_journal(tmp_path):
    picks = [pick("2026-12-01", "AAA"), pick("2026-12-02", "BBB", "Bearish")]
    bars = {t: with_volume(flat_bars(), 1_000_000) for t in ("AAA", "BBB", "SPY")}
    s = book.rebuild(tmp_path, picks, pubs(picks), lambda tickers: bars, ts("2026-12-31T12:00:00"))
    first = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    book.rebuild(tmp_path, picks, pubs(picks), None, ts("2027-03-01T12:00:00"))  # offline, from the saved bars
    assert first == {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    assert set(first) == {"trades.csv", "bars.csv.gz", "summary.json", "report.json"}
    import csv
    rows = list(csv.DictReader((tmp_path / "trades.csv").open()))
    mark = "rebuilt afterwards on 2026-12-31, from calls published at the time"
    assert rows and all(r["mark"] == mark for r in rows)
    assert s["mark"] == mark and s["trades"] == 2 and s["shorts"] == 1
    assert len(s["sessions"]) == 40 and s["sessions"][-1] == "2026-12-30" and len(s["no_scan"]) == 38
    assert s["end_equity"] == pytest.approx(100000 - 2 * 2000 * 0.0030, abs=0.05)


def test_rebuild_fetches_only_what_the_saved_bars_lack(tmp_path):
    picks = [pick("2026-12-01", "AAA"), pick("2026-12-02", "BBB", "Bearish")]
    bars = {t: with_volume(flat_bars(), 1_000_000) for t in ("AAA", "BBB", "SPY")}
    book._write_bars(tmp_path / "bars.csv.gz", {"AAA": flat_bars(end="2026-12-30"), "SPY": flat_bars(end="2026-12-30")})
    asked = []

    def fetch(tickers):
        asked.append(tickers)
        return {t: bars[t] for t in tickers}

    s = book.rebuild(tmp_path, picks, pubs(picks), fetch, ts("2026-12-31T12:00:00"))
    assert asked == [["BBB"]] and s["trades"] == 2


def test_page_data_has_an_empty_live_part_then_the_journals_trades(tmp_path):
    picks = [pick("2027-01-04", "AAA")]
    journal_path, page, fetch = tmp_path / "journal.csv", tmp_path / "paper.json", None
    fetch = lambda tickers: {t: flat_bars() for t in tickers}  # noqa: E731
    book.write_page(page, journal_path, tmp_path / "none", {}, ts("2026-12-31T12:00:00"))
    live = json.loads(page.read_text())["live"]
    assert (live["start"], live["days_done"], live["of"], live["closed"]) == ("2027-01-04", 0, 20, [])
    for night in ("2026-12-31T23:00:00", NIGHT1, LATE):
        book.nightly(journal_path, picks, pubs(picks), fetch, ts(night), page=page)
    live = json.loads(page.read_text())["live"]
    assert (live["days_done"], live["trades"], live["longs"]) == (12, 1, 1)  # NYSE is closed 01-18
    t = live["closed"][0]
    assert (t["ticker"], t["market"], t["side"], t["entry"], t["exit"], t["reason"]) == (
        "AAA", "NYSE", "long", 100.0, 100.0, "time")
    assert not list(tmp_path.glob("*.tmp"))


def test_the_nightly_workflow_runs_the_book_so_that_it_cannot_stop_the_scan():
    text = (book.config.ROOT / ".github/workflows/daily-scan.yml").read_text(encoding="utf-8")
    step = text[text.index("- name: Paper book"):text.index("- name: Commit reports")]
    assert "continue-on-error: true" in step and "python -m scanner.paper.book nightly" in step
    assert "secrets." not in step and "token" not in step.lower()
    assert text.index("- name: Call log check") < text.index("- name: Paper book")
    assert "data/paper/book/journal.csv data/paper/book/marks.csv site/data" in text


def feed(changes=None, scale=1.0, gone=()):
    """A fake fetch: flat bars with `changes`, every price times `scale`, tickers in `gone` missing."""
    def fetch(tickers):
        return {t: [(d, *(x * scale for x in ohlc)) for d, *ohlc in flat_bars(changes=None if t == "SPY" else changes)]
                for t in tickers if t not in gone}
    return fetch


def test_the_first_run_decides_entries_fill_20_days_then_it_ends_by_itself(tmp_path):
    days = nyse_calendar.sessions("2027-01-04", 20)
    picks = [pick("2026-12-31", "AAA"), pick("2026-12-31", "INFY.NS"),
             pick(days[-2], "LAST"), pick(days[-1], "AFTER")]
    path = tmp_path / "journal.csv"
    first = book.nightly(path, picks, pubs(picks), feed(), ts("2026-12-31T23:00:00"))
    assert pay(of(first, "DECISION", "AAA")[0])["entry_session"] == "2027-01-04"
    assert "outside" in pay(of(first, "SKIP", "INFY.NS")[0])["reason"]  # India opens on 1 January, before day 1
    for night in (days[-2], days[-1], "2027-02-10"):
        book.nightly(path, picks, pubs(picks), feed(), ts(night + "T23:00:00"))
    rows = journal.read(path)
    assert pay(of(rows, "DECISION", "LAST")[0])["entry_session"] == days[-1]
    assert not of(rows, "DECISION", "AFTER") and len(of(rows, "EXIT")) == 2

    def refuse(tickers):
        raise AssertionError("fetched after the end")

    assert book.nightly(path, picks, pubs(picks), refuse, ts("2027-02-11T23:00:00")) == []


def test_every_night_marks_open_positions_and_a_vanished_stock_closes_at_the_last_one(tmp_path):
    picks = [pick("2026-12-31", "AAA")]
    path, marks = tmp_path / "journal.csv", tmp_path / "marks.csv"
    up = {"2027-01-04": (100, 102, 99, 101), "2027-01-05": (101, 104, 100, 103)}
    for night in ("2026-12-31", "2027-01-05"):
        book.nightly(path, picks, pubs(picks), feed(up), ts(night + "T23:00:00"))
    before = marks.read_text()
    book.nightly(path, picks, pubs(picks), feed(up), ts("2027-01-05T23:00:00"))
    assert marks.read_text() == before  # a second run adds nothing
    book.nightly(path, picks, pubs(picks), feed(up), ts("2027-01-06T23:00:00"))
    after = marks.read_text()
    assert after.startswith(before) and calllog.compare_to_base(before, after, book.MARK_COLS, strict=True) == []
    assert calllog.verify(after, book.MARK_COLS)["ok"] and "2027-01-05,103.0" in after
    book.nightly(path, picks, pubs(picks), feed(up, gone=("AAA",)), ts("2027-01-25T23:00:00"))
    ex = pay(of(journal.read(path), "EXIT")[0])
    assert (ex["reason"], ex["exit_price"]) == ("price stopped", 103.0)
    assert ex["exit_session"] > "2027-01-05"


def test_a_split_rescales_the_position_and_an_unclear_change_is_not_booked_as_a_win(tmp_path):
    picks = [pick("2026-12-31", "AAA")]
    up = {"2027-01-04": (100, 102, 99, 101), "2027-01-08": (101, 104, 100, 103)}

    def play(name, later):
        path = tmp_path / name / "journal.csv"
        for night, fetch in (("2026-12-31", feed(up)), ("2027-01-05", feed(up)), ("2027-01-20", later)):
            book.nightly(path, picks, pubs(picks), fetch, ts(night + "T23:00:00"))
        return journal.read(path)

    plain, split = play("plain", feed(up)), play("split", feed(up, scale=0.5))
    s = pay(of(split, "SPLIT")[0])
    fill = pay(of(split, "FILL")[0])
    assert (s["factor"], s["entry_price"], s["stop"], s["target"]) == (
        0.5, 50.0, fill["stop"] / 2, fill["target"] / 2)
    assert s["shares"] == pytest.approx(2 * fill["notional"] / fill["entry_price"])
    a, b = pay(of(plain, "EXIT")[0]), pay(of(split, "EXIT")[0])
    assert (b["reason"], b["exit_price"]) == (a["reason"], a["exit_price"] / 2) and b["pnl"] == a["pnl"] > 0
    odd = play("odd", feed({**up, "2027-01-04": (100, 202, 99, 202)}))  # only the close moved: no split explains it
    ex = pay(of(odd, "EXIT")[0])
    assert ex["history_unclear"] is True and ex["pnl"] == 0 == ex["return"] and not of(plain, "SPLIT")


def test_the_backup_run_after_midnight_utc_counts_only_sessions_that_have_opened(tmp_path):
    picks = [pick("2027-01-04", "AAA")]
    journal_path, page = tmp_path / "journal.csv", tmp_path / "paper.json"
    for night in ("2026-12-31T23:00:00", NIGHT1, "2027-01-05T03:47:00"):
        book.nightly(journal_path, picks, pubs(picks), feed(), ts(night), page=page)
    live = json.loads(page.read_text())["live"]
    assert live["days_done"] == 1  # 5 January has not opened at 03:47 UTC
    assert [r[0] for r in live["curve"]] == ["2027-01-04"]


@pytest.mark.parametrize("gone", [("SPY",), ("SPY", "SSS", "AAA")])
def test_without_the_feed_no_short_is_refused_by_the_limits_and_the_night_is_named(tmp_path, capsys, gone):
    picks = [pick("2027-01-04", "SSS", "Bearish"), pick("2027-01-04", "AAA")]
    journal_path = tmp_path / "journal.csv"
    new = book.nightly(journal_path, picks, pubs(picks), feed(gone=gone), ts(NIGHT1))
    reasons = {(r["ticker"], pay(r)["reason"]) for r in of(new, "SKIP")}
    assert ("*", "gap: no prices") in reasons and ("SSS", "no prices: the short limits could not be measured") in reasons
    assert not any(why.startswith("short refused") for _, why in reasons)
    assert [r["ticker"] for r in of(new, "DECISION")] == ["AAA"]
    assert "::warning title=Paper book::no prices" in capsys.readouterr().out


@pytest.mark.parametrize("name", ["journal.csv", "marks.csv"])
def test_a_damaged_file_gets_its_own_warning_that_says_what_to_do(tmp_path, monkeypatch, capsys, name):
    journal_path = tmp_path / "journal.csv"
    picks = [pick("2027-01-04", "AAA")]
    for night in (NIGHT1, "2027-01-07T23:00:00"):
        book.nightly(journal_path, picks, pubs(picks), feed(), ts(night))
    damaged = tmp_path / name
    damaged.write_text(damaged.read_text().replace("AAA", "AAB", 1))
    monkeypatch.setattr(book, "JOURNAL_PATH", journal_path)
    monkeypatch.setattr(book, "PAGE_PATH", tmp_path / "paper.json")
    monkeypatch.setattr(book, "load_inputs", lambda: ([], {}))
    with pytest.raises(SystemExit) as stop:
        book.main(["nightly"])
    out = capsys.readouterr().out
    assert stop.value.code == 3 and "will not repair itself" in out and "git log -- data/paper/book" in out
    assert "next run" not in out
    text = (book.config.ROOT / ".github/workflows/daily-scan.yml").read_text(encoding="utf-8")
    assert '[ "$?" = 3 ] || echo "::warning title=Paper book::not updated tonight' in text


@pytest.mark.parametrize("name", ["journal.csv", "marks.csv"])
def test_the_log_check_catches_a_cut_tail_of_the_book_files(tmp_path, monkeypatch, capsys, name):
    import importlib.util
    import subprocess

    spec = importlib.util.spec_from_file_location("check_call_log", book.config.ROOT / "scripts/check_call_log.py")
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    cols = journal.COLS if name == "journal.csv" else book.MARK_COLS
    rows = [["2027-01-0%d" % n, *["x"] * (len(cols) - 1)] for n in (4, 5)]
    base = calllog.render(rows, cols)
    (tmp_path / "data/paper/book").mkdir(parents=True)
    (tmp_path / "data/paper/book" / name).write_text(calllog.render(rows[:1], cols))
    monkeypatch.setattr(check, "ROOT", tmp_path)

    def git_show(args, **kw):
        found = args[2].endswith(name)
        return subprocess.CompletedProcess(args, 0 if found else 1, base if found else "", "")

    monkeypatch.setattr(check.subprocess, "run", git_show)
    monkeypatch.setattr("sys.argv", ["check", "--base", "main"])
    assert check.main() == 1
    assert f"{name}: 1 frozen rows were removed" in capsys.readouterr().out


def test_page_data_lists_voided_picks_with_their_reason_and_company_names(tmp_path):
    picks = [pick("2027-01-04", "AAA"), pick("2027-01-04", "BBB")]
    journal_path, page = tmp_path / "journal.csv", tmp_path / "paper.json"
    (tmp_path / "latest.json").write_text(json.dumps({"stocks": [{"ticker": "AAA", "name": "Triple A Inc."}]}))
    late = pubs(picks)
    book.nightly(journal_path, picks, late, feed(), ts(NIGHT1))
    late[("2027-01-04", "BBB", "swing", "")] = ts("2027-01-06T00:00:00")  # merged after its planned open
    book.nightly(journal_path, picks, late, feed(), ts(LATE), page=page, rebuilt_dir=tmp_path / "none")
    live = json.loads(page.read_text())["live"]
    assert [(v["ticker"], v["day"]) for v in live["voided"]] == [("BBB", "2027-01-05")]
    assert live["voided"][0]["reason"].startswith("published after the planned open")
    assert live["closed"][0]["name"] == "Triple A Inc."
