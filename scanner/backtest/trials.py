"""The trial log: append-only, sealed with the same hash chain as the paper journal (scanner.calllog).

GENESIS (once) fixes the start of the final period. IDEA is written before a run touches any data, and the
number of IDEA rows is the number of ideas tried, so a crashed or killed run counts too. Then FINAL_OPEN
if the locked period is opened, and RESULT or FAILED.

The chain catches an edited, removed or reordered row. It cannot see rows cut off the END of the file;
only the version history in git shows that, so commit the log after every run.
"""
from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path

from scanner import calllog
from scanner.backtest import config

COLS = ["date", "trial", "event", "rule", "written_at", "payload"]
EVENTS = ("GENESIS", "IDEA", "FINAL_OPEN", "RESULT", "FAILED")


class TrialLogError(ValueError):
    pass


def read(path) -> list[dict]:
    """All rows, or TrialLogError when the chain does not hold."""
    path = Path(path)
    if not path.exists():
        return []
    text = path.read_text(encoding="utf-8")
    seal = calllog.verify(text, COLS)
    if not seal["ok"]:
        raise TrialLogError(f"trial log {path} does not verify: {seal['error']}")
    rows = [dict(zip(COLS, r)) for r in calllog.read_raw(text, COLS)]
    if not rows or rows[0]["event"] != "GENESIS":
        raise TrialLogError(f"trial log {path} does not start with GENESIS")
    fixed = json.loads(rows[0]["payload"])["final_start"]
    if fixed != config.FINAL_START:
        raise TrialLogError(f"this log locked the final period at {fixed}, the code now says {config.FINAL_START}")
    return rows


def head(path) -> str:
    return calllog.verify(Path(path).read_text(encoding="utf-8"), COLS)["head"]


@contextmanager
def _only_writer(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = path.with_name(path.name + ".lock")
    try:
        lock.open("x").close()
    except FileExistsError:
        raise TrialLogError(f"{lock} exists: another run is writing, or one was killed while writing") from None
    try:
        yield
    finally:
        lock.unlink()


def _row(trial, event, rule, now, payload):
    return {"date": now[:10], "trial": trial, "event": event, "rule": rule, "written_at": now,
            "payload": json.dumps(payload, sort_keys=True)}


def _write(path, rows):
    calllog.write_sealed(Path(path), [[r[c] for c in COLS] for r in rows], COLS)


def open_idea(path, rule: str, now: str, payload: dict) -> str:
    """Write the idea down and return its trial id."""
    with _only_writer(Path(path)):
        rows = read(path) or [_row("", "GENESIS", "", now, {"final_start": config.FINAL_START})]
        trial = f"T{1 + sum(r['event'] == 'IDEA' for r in rows):04d}"
        _write(path, [*rows, _row(trial, "IDEA", rule, now, payload)])
    return trial


def add(path, trial: str, event: str, rule: str, now: str, payload: dict) -> None:
    with _only_writer(Path(path)):
        rows = read(path)
        had = [r["event"] for r in rows if r["trial"] == trial]
        if event not in EVENTS[2:] or "IDEA" not in had or event in had or {"RESULT", "FAILED"} & set(had):
            raise TrialLogError(f"{event} is not allowed for {trial or 'no trial'} after {had}")
        _write(path, [*rows, _row(trial, event, rule, now, payload)])


def ideas(rows) -> list[dict]:
    return [json.loads(r["payload"]) for r in rows if r["event"] == "IDEA"]


def times_opened(rows) -> int:
    return sum(r["event"] == "FINAL_OPEN" for r in rows)


def refuse_second_look(path, rule: str) -> None:
    """The final period opens once per rule, whatever the dates, names or parameters. A second look is not a test."""
    for r in read(path):
        if r["event"] == "FINAL_OPEN" and r["rule"] == rule:
            raise TrialLogError(f"the final period was already opened for {rule} in {r['trial']}, it opens once")


def build_sharpes(rows) -> list[float]:
    """Daily build-period Sharpe of every finished run that has one."""
    got = [json.loads(r["payload"])["build_sharpe_daily"] for r in rows if r["event"] == "RESULT"]
    return [s for s in got if s is not None]
