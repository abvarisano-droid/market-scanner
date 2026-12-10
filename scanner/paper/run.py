"""CLI for the decide step.

    uv run python -m scanner.paper.run --dry-run

Reads data/latest_scan.json, builds the shortlist and appends DECISION and SKIP rows for the three
arms. ``--dry-run`` writes to data/paper-dryrun/ (or --out), starts that journal with a dry-run
GENESIS row, and uses an offline stub in place of the API: it never builds a real client. Without
``--dry-run`` the journal must already hold the real GENESIS row (a later phase writes it); a real
client is used only when ANTHROPIC_API_KEY is set, otherwise the model arms fall back to flagged
rules picks. A real run takes no --out and no --now, needs a session after the scan date, and always
reads and writes the committed data/paper (usage file, raw records, journal); the prompt and rules
files must still match the pins in GENESIS or the model arms write a pin_mismatch SKIP.

``--bars PATH`` is a JSON file {ticker: [[date, open, high, low, close, volume], ...]} that gives the
shortlist its real ATR14 and 20 day dollar volume (bars after the scan date are ignored). A real run
needs it and errors without it; a dry run may omit it and then uses the offline ATR proxy.

Re-running for the same scan date and entry session adds nothing. The default entry session is the
next NYSE session after the scan date (scanner.paper.nyse_calendar: weekends and holidays skipped).
"""
from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from scanner.paper import config, decide, journal, nyse_calendar, pins, shortlist


class DryRunClient:
    """Offline stand-in for the Anthropic client: a fixed, valid reply built from the message it is sent."""

    def __init__(self):
        self.messages = SimpleNamespace(create=self._create)

    def _create(self, **kw):
        body = json.loads(kw["messages"][0]["content"].split("\n", 1)[1])
        picks = [{"ticker": e["ticker"], "thesis": "Dry run stub reply, not a model answer.",
                  "signals_cited": ["short_term_score", "swing_score"], "confidence": 0.55,
                  "invalidation": "stub: closes below the 20 day average"} for e in body["shortlist"][:5]]
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text=json.dumps({"picks": picks}))], stop_reason="end_turn",
            model=decide.MODEL,
            usage=SimpleNamespace(input_tokens=1500, output_tokens=600, cache_read_input_tokens=0,
                                  cache_creation_input_tokens=0))


def _aware(text: str) -> datetime:
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise argparse.ArgumentTypeError("--now needs a UTC offset, like 2026-12-08T22:00:00-05:00")
    return dt


def _pay(r):
    try:
        return json.loads(r["payload"])
    except ValueError:
        return {}


def build_client():
    """The real client: one billed attempt per call (no SDK retries) with a 60 second timeout, so one hold covers it."""
    import anthropic
    return anthropic.Anthropic(timeout=60.0, max_retries=0)


def _real_genesis(rows) -> bool:
    """True when the journal starts with a GENESIS row that is not a dry-run one."""
    if not (bool(rows) and rows[0]["event"] == "GENESIS" and not _pay(rows[0]).get("dry_run")):
        return False
    p = _pay(rows[0]).get("pins")
    return isinstance(p, dict) and bool(p.get("prompt")) and bool(p.get("rules"))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Paper trader decide step")
    ap.add_argument("--dry-run", action="store_true", help="offline stub client, writes to data/paper-dryrun/")
    ap.add_argument("--out", help="output folder (default data/paper-dryrun for --dry-run, else data/paper)")
    ap.add_argument("--scan", default="data/latest_scan.json")
    ap.add_argument("--now", type=_aware, help="aware ISO time; default is the current time")
    ap.add_argument("--session", help="entry session date YYYY-MM-DD; default the next NYSE session after the scan date")
    ap.add_argument("--bars", help="JSON {ticker: [[date,o,h,l,c,v],...]}; required for a real run, optional for --dry-run")
    ap.add_argument("--arms", nargs="+", default=list(decide.ARMS), choices=decide.ARMS)
    a = ap.parse_args(argv)

    root = config.ROOT
    if not a.dry_run:
        if a.out:
            ap.error("--out is only for --dry-run; a real run always writes to the committed data/paper")
        if a.now:
            ap.error("--now is only for --dry-run; a real run uses the current time")
    out = Path(a.out) if a.out else root / (config.DRYRUN_DIR if a.dry_run else "data/paper")
    scan_path = Path(a.scan) if Path(a.scan).is_absolute() else root / a.scan
    scan = json.loads(scan_path.read_text(encoding="utf-8"))
    scan_date = scan["date"]
    try:
        session = a.session or nyse_calendar.next_session(scan_date)
    except ValueError as e:
        ap.error(str(e))
    now = a.now or datetime.now(timezone.utc)

    jpath = out / "journal.csv"
    existing = journal.read(jpath)
    if not a.dry_run:
        if session <= scan_date:
            ap.error(f"entry session {session} must be after the scan date {scan_date}")
        if not _real_genesis(existing):
            ap.error("the journal has no real GENESIS row; a real run needs one (a later phase writes it)")
        if not a.bars:
            ap.error("a real run needs --bars (real ATR and dollar volume); only --dry-run may omit it")
    bars = None
    if a.bars:
        bp = Path(a.bars) if Path(a.bars).is_absolute() else root / a.bars
        bars = json.loads(bp.read_text(encoding="utf-8"))
        if not isinstance(bars, dict):
            ap.error(f"--bars must be a JSON object {{ticker: bars}}, got {type(bars).__name__}")
        if not bars and not a.dry_run:
            ap.error("--bars is empty; a real run needs bars for the shortlist names")
    todo = [arm for arm in a.arms
            if not any(r["event"] in ("DECISION", "SKIP") and r["arm"] == arm and r["session"] == session
                       and r["date"] == scan_date and _pay(r).get("kind", "day") == "day" for r in existing)]
    if not todo:
        print(f"already decided: {scan_date} for session {session}")
        return 0

    prompt_text = (root / config.PROMPT_PATH).read_text(encoding="utf-8")
    if a.dry_run:
        client = DryRunClient()
        usage_path, raw_dir = out / "ai_usage.json", out / "raw"
        expected = _pay(existing[0]).get("pins") if existing else pins.pin_hashes()
    else:
        client = build_client() if os.getenv("ANTHROPIC_API_KEY") else None
        # the total cap and the raw records always live in the committed folder, never a caller's path
        usage_path, raw_dir = root / config.USAGE_PATH, root / config.RAW_DIR
        expected = _pay(existing[0]).get("pins")
    rows = decide.decide_day(shortlist.build_shortlist(scan, bars=bars, as_of=scan_date), date=scan_date, session=session, now=now, client=client,
                             usage_path=usage_path, raw_dir=raw_dir, prompt_text=prompt_text, arms=todo,
                             expected_pins=expected or None)
    if a.dry_run and not existing:
        rows.insert(0, {"date": scan_date, "ticker": "", "event": "GENESIS", "arm": "", "session": "",
                        "decided_at": now.isoformat(),
                        "payload": json.dumps({"dry_run": True, "rules_version": config.RULES_VERSION,
                                               "model": decide.MODEL, "pins": pins.pin_hashes()}, sort_keys=True)})
    journal.append(jpath, rows)
    for arm in todo:
        n = sum(1 for r in rows if r["event"] == "DECISION" and r["arm"] == arm)
        print(f"{arm}: {n} picks")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
