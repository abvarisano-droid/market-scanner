import csv
import io
import json
import random

import pytest

from scanner import calllog
from scanner.paper import journal

COLS = journal.COLS


def row(date="2026-12-10", ticker="AAA", event="DECISION", arm="A", session="s1", payload=None, decided_at=None):
    return {
        "date": date,
        "ticker": ticker,
        "event": event,
        "arm": arm,
        "session": session,
        "decided_at": decided_at or f"{date}T14:00:00Z",
        "payload": json.dumps(payload if payload is not None else {"k": 1}, sort_keys=True, separators=(",", ":")),
    }


def genesis():
    return row(date="2026-12-09", ticker="", event="GENESIS", arm="", session="", payload={"v": 1})


def build(tmp_path, n=24, name="journal.csv"):
    p = tmp_path / name
    rows = [genesis()]
    for i in range(n - 1):
        rows.append(row(date=f"2026-12-{10 + i // 4:02d}", ticker=f"T{i}", arm="AB"[i % 2], session=f"s{i}",
                        payload={"i": i, "px": 10 + i}))
    journal.append(p, rows)
    return p


def parse(text):
    return [list(r) for r in csv.reader(io.StringIO(text))]


def dump(table):
    buf = io.StringIO()
    csv.writer(buf, lineterminator="\n").writerows(table)
    return buf.getvalue()


def test_columns_order():
    assert COLS == ["date", "ticker", "event", "arm", "session", "decided_at", "payload"]


def test_append_keeps_verify_ok_and_strict_compare_passes(tmp_path):
    p = build(tmp_path)
    base = p.read_text(encoding="utf-8")
    assert journal.verify_file(p)["ok"]
    journal.append(p, [row(date="2026-12-20", ticker="ZZZ"), row(date="2026-12-20", ticker="YYY", event="SKIP")])
    head = p.read_text(encoding="utf-8")
    res = journal.verify_file(p)
    assert res["ok"] and res["n"] == 26
    assert journal.compare_to_base_strict(base, head) == []
    assert [r["ticker"] for r in journal.read(p)][-2:] == ["ZZZ", "YYY"]


def test_property_any_single_field_edit_fails_verify(tmp_path):
    p = build(tmp_path)
    table = parse(p.read_text(encoding="utf-8"))
    rng = random.Random(1234)
    for _ in range(300):
        t = [r[:] for r in table]
        i = rng.randrange(1, len(t))
        j = rng.randrange(len(t[0]))
        old = t[i][j]
        t[i][j] = old + rng.choice(["x", "0", " ", "9"]) if rng.random() < 0.5 else rng.choice(["Z", "2027-01-01", "{}"])
        if t[i][j] == old:
            continue
        assert not calllog.verify(dump(t), COLS)["ok"], (i, j)


def test_property_any_row_removal_fails_verify(tmp_path):
    p = build(tmp_path)
    table = parse(p.read_text(encoding="utf-8"))
    rng = random.Random(99)
    for _ in range(250):
        t = [r[:] for r in table]
        i = rng.randrange(1, len(t) - 1)  # not the last row: tail truncation is caught by strict compare
        del t[i]
        assert not calllog.verify(dump(t), COLS)["ok"], i


def test_property_adjacent_reorder_fails_verify(tmp_path):
    p = build(tmp_path)
    table = parse(p.read_text(encoding="utf-8"))
    rng = random.Random(7)
    for _ in range(250):
        t = [r[:] for r in table]
        i = rng.randrange(1, len(t) - 1)
        # swap row bodies, leave chain values in place
        a, b = t[i][:-1], t[i + 1][:-1]
        assert a != b
        t[i][:-1], t[i + 1][:-1] = b, a
        assert not calllog.verify(dump(t), COLS)["ok"], i


def test_tail_removal_caught_by_strict_compare(tmp_path):
    p = build(tmp_path)
    base = p.read_text(encoding="utf-8")
    lines = base.splitlines(keepends=True)
    head = "".join(lines[:-1])
    assert calllog.verify(head, COLS)["ok"]
    assert journal.compare_to_base_strict(base, head)


def test_strict_compare_flags_edited_decision_even_if_chain_recomputed(tmp_path):
    p = build(tmp_path)
    base = p.read_text(encoding="utf-8")
    rows = [[r[c] for c in COLS] for r in journal.read(p)]
    k = next(i for i, r in enumerate(rows) if r[2] == "DECISION")
    rows[k][6] = json.dumps({"forged": True})
    head = calllog.render(rows, COLS)
    assert calllog.verify(head, COLS)["ok"]
    problems = journal.compare_to_base_strict(base, head)
    assert problems and "frozen row" in problems[0]


def test_genesis_twice_refused(tmp_path):
    p = build(tmp_path)
    with pytest.raises(journal.JournalError):
        journal.append(p, [genesis()])


def test_first_row_must_be_genesis(tmp_path):
    with pytest.raises(journal.JournalError):
        journal.append(tmp_path / "j.csv", [row()])
    assert not (tmp_path / "j.csv").exists()


def test_genesis_twice_in_one_batch_refused(tmp_path):
    with pytest.raises(journal.JournalError):
        journal.append(tmp_path / "j.csv", [genesis(), genesis()])


def test_duplicate_fill_refused(tmp_path):
    p = build(tmp_path)
    fill = row(ticker="FFF", event="FILL", payload={"entry_session": "2026-12-11", "px": 5})
    assert not journal.has_fill(p, "A", "FFF", "2026-12-11")
    journal.append(p, [fill])
    assert journal.has_fill(p, "A", "FFF", "2026-12-11")
    assert not journal.has_fill(p, "B", "FFF", "2026-12-11")
    assert not journal.has_fill(p, "A", "FFF", "2026-12-12")
    before = p.read_text(encoding="utf-8")
    with pytest.raises(journal.JournalError):
        journal.append(p, [fill])
    assert p.read_text(encoding="utf-8") == before


def test_duplicate_exit_refused_and_distinct_entry_session_allowed(tmp_path):
    p = build(tmp_path)
    ex = row(ticker="EEE", event="EXIT", payload={"entry_session": "2026-12-11"})
    journal.append(p, [ex])
    with pytest.raises(journal.JournalError):
        journal.append(p, [ex])
    journal.append(p, [row(ticker="EEE", event="EXIT", payload={"entry_session": "2026-12-12"})])
    assert journal.verify_file(p)["ok"]


def test_duplicate_void_refused(tmp_path):
    p = build(tmp_path)
    vd = row(ticker="VVV", event="VOID", payload={"entry_session": "2026-12-11"})
    journal.append(p, [vd])
    with pytest.raises(journal.JournalError):
        journal.append(p, [vd])


def test_exit_after_void_refused(tmp_path):
    p = build(tmp_path)
    journal.append(p, [row(ticker="VVV", event="VOID", payload={"entry_session": "2026-12-11"})])
    before = p.read_text(encoding="utf-8")
    with pytest.raises(journal.JournalError):
        journal.append(p, [row(ticker="VVV", event="EXIT", payload={"entry_session": "2026-12-11"})])
    assert p.read_text(encoding="utf-8") == before


def test_void_after_exit_refused(tmp_path):
    p = build(tmp_path)
    journal.append(p, [row(ticker="VVV", event="EXIT", payload={"entry_session": "2026-12-11"})])
    before = p.read_text(encoding="utf-8")
    with pytest.raises(journal.JournalError):
        journal.append(p, [row(ticker="VVV", event="VOID", payload={"entry_session": "2026-12-11"})])
    assert p.read_text(encoding="utf-8") == before


def test_exit_and_void_in_one_batch_refused(tmp_path):
    p = build(tmp_path)
    with pytest.raises(journal.JournalError):
        journal.append(p, [row(ticker="VVV", event="EXIT", payload={"entry_session": "s"}),
                           row(ticker="VVV", event="VOID", payload={"entry_session": "s"})])


def test_void_for_other_entry_session_allowed_after_exit(tmp_path):
    p = build(tmp_path)
    journal.append(p, [row(ticker="VVV", event="EXIT", payload={"entry_session": "2026-12-11"})])
    journal.append(p, [row(ticker="VVV", event="VOID", payload={"entry_session": "2026-12-12"})])
    assert journal.verify_file(p)["ok"]


def test_duplicate_fill_within_one_batch_refused(tmp_path):
    p = build(tmp_path)
    fill = row(ticker="FFF", event="FILL", payload={"entry_session": "s"})
    with pytest.raises(journal.JournalError):
        journal.append(p, [fill, fill])


def test_bad_event_refused(tmp_path):
    p = build(tmp_path)
    before = p.read_text(encoding="utf-8")
    with pytest.raises(journal.JournalError):
        journal.append(p, [row(event="BOGUS")])
    assert p.read_text(encoding="utf-8") == before


def test_bad_payload_refused(tmp_path):
    p = build(tmp_path)
    bad = row()
    bad["payload"] = "not json {"
    with pytest.raises(journal.JournalError):
        journal.append(p, [bad])


def test_append_to_tampered_file_refused(tmp_path):
    p = build(tmp_path)
    text = p.read_text(encoding="utf-8").replace("T3", "T9", 1)
    p.write_text(text, encoding="utf-8", newline="")
    assert not journal.verify_file(p)["ok"]
    with pytest.raises(journal.JournalError):
        journal.append(p, [row(ticker="NEW")])
    assert p.read_text(encoding="utf-8") == text
