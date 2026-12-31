"""Append-only sealed journal for the paper trader (data/paper/journal.csv).

Built on ``scanner.calllog``: every row carries a chain value, ``verify`` catches hand edits and
``compare_to_base_strict`` catches edits that also recompute the chain. This module adds event
validation, the one-time GENESIS row and the once-only FILL and EXIT rule.
"""
from __future__ import annotations

import json
from pathlib import Path

from scanner import calllog

COLS = ["date", "ticker", "event", "arm", "session", "decided_at", "payload"]
EVENTS = ("GENESIS", "DECISION", "SKIP", "FILL", "SPLIT","EXIT", "VOID", "VERSION", "LESSON", "INTERVENTION")
ONCE_EVENTS = ("FILL", "EXIT", "VOID")
CLOSING_EVENTS = ("EXIT", "VOID")


class JournalError(ValueError):
    pass


def _text(path: Path) -> str:
    return Path(path).read_text(encoding="utf-8") if Path(path).exists() else ""


def read(path) -> list[dict]:
    text = _text(path)
    if not text.strip():
        return []
    return [dict(zip(COLS, r)) for r in calllog.read_raw(text, COLS)]


def verify_file(path) -> dict:
    text = _text(path)
    if not text.strip():
        return {"ok": True, "n": 0, "head": calllog.GENESIS, "first_bad": None, "error": ""}
    return calllog.verify(text, COLS)


def compare_to_base_strict(base_text: str, head_text: str) -> list[str]:
    return calllog.compare_to_base(base_text, head_text, COLS, strict=True)


def _entry_key(r: dict):
    try:
        entry = json.loads(r["payload"]).get("entry_session")
    except (ValueError, AttributeError):
        entry = None
    return (r["event"], r["arm"], r["ticker"], entry)


def has_fill(path, arm: str, ticker: str, session: str) -> bool:
    return any(_entry_key(r) == ("FILL", arm, ticker, session) for r in read(path))


def _clean(r: dict) -> dict:
    if set(r) != set(COLS):
        raise JournalError(f"row must have exactly the columns {COLS}")
    out = {c: "" if r[c] is None else str(r[c]) for c in COLS}
    if out["event"] not in EVENTS:
        raise JournalError(f"unknown event {out['event']!r}")
    try:
        json.loads(out["payload"])
    except ValueError as e:
        raise JournalError(f"payload is not JSON text: {e}") from None
    return out


def append(path, rows: list[dict]) -> None:
    path = Path(path)
    new = [_clean(r) for r in rows]
    if not new:
        return
    existing = read(path)
    if existing:
        res = verify_file(path)
        if not res["ok"]:
            raise JournalError(f"journal does not verify, refusing to append: {res['error']}")
    elif path.exists() and path.read_text(encoding="utf-8").strip():
        raise JournalError("journal has content but no rows, refusing to append")
    allrows = existing + new
    if allrows[0]["event"] != "GENESIS":
        raise JournalError("the first row of the journal must be GENESIS")
    if sum(r["event"] == "GENESIS" for r in allrows) > 1:
        raise JournalError("GENESIS is allowed only once")
    seen = {_entry_key(r) for r in existing if r["event"] in ONCE_EVENTS}
    for r in new:
        if r["event"] in ONCE_EVENTS:
            k = _entry_key(r)
            if k in seen:
                raise JournalError(f"duplicate {r['event']} for arm={k[1]!r} ticker={k[2]!r} entry_session={k[3]!r}")
            if r["event"] in CLOSING_EVENTS:
                other = "VOID" if r["event"] == "EXIT" else "EXIT"
                if (other,) + k[1:] in seen:
                    raise JournalError(f"{r['event']} refused: {other} already recorded for "
                                       f"arm={k[1]!r} ticker={k[2]!r} entry_session={k[3]!r}")
            seen.add(k)
    calllog.write_sealed(path, [[r[c] for c in COLS] for r in allrows], COLS)
