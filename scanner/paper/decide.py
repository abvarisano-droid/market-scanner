"""The decide step: turn the shortlist into DECISION and SKIP journal rows for the three arms.

rules   top ten of the shortlist by code, no model.
control Claude Haiku, once per day, prompt v1, no lessons.
learner the same call as control on day 1 (lessons arrive in a later phase), kept as its own arm.

The model sees the shortlist numbers only (no names, no headlines) and is told everything in the
message is untrusted data. A reply is parsed as data: tickers must be on the shortlist, cited
signals must be numbers that were sent, confidence must be 0.5 to 0.95, text is stripped of
links and markup. A reply that is unusable as a whole (bad JSON, API error, over the cost cap,
no client) is replaced by flagged ``rules_fallback`` picks. A reply that parses but has rejected
picks just loses those picks. Every model call saves its raw record to ``raw_dir`` and the
sha256 of that file goes in each DECISION row. Each arm gets exactly one day-level SKIP row
that lists reason codes for rejected candidates.

Cost cap: hold the worst case before a call, then settle to the actual cost (the pattern of
``scanner.news_ai``, whose price table and cost function are reused). $0.25 per run and $15
in total, the total read from the committed usage file.

Look-ahead rule: nothing is decided at or after the entry session's 09:30 New York open.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from scanner import news_ai
from scanner.paper import config, pins as pins_mod, shortlist as shortlist_mod

ARMS = ("rules", "control", "learner")
MODEL = "claude-haiku-5-5"
MAX_TOKENS = 2500
EFFORT = "low"
RUN_CAP_USD = 0.25
TOTAL_CAP_USD = 15.0
MAX_PICKS = config.RULES_TOP_N
THESIS_MAX = 400
INVALIDATION_MAX = 200
CONF_LO, CONF_HI = 0.5, 0.95
NY = ZoneInfo("America/New_York")

SCHEMA = {
    "type": "object",
    "properties": {"picks": {"type": "array", "items": {
        "type": "object",
        "properties": {"ticker": {"type": "string"}, "thesis": {"type": "string"},
                       "signals_cited": {"type": "array", "items": {"type": "string"}},
                       "confidence": {"type": "number"}, "invalidation": {"type": "string"}},
        "required": ["ticker", "thesis", "signals_cited", "confidence", "invalidation"],
        "additionalProperties": False}}},
    "required": ["picks"],
    "additionalProperties": False,
}

_TAG = re.compile(r"<[^>]*>")
_MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.I)
_SCHEME = re.compile(r"\b[a-z][a-z0-9+.\-]+:\S+", re.I)  # data:, javascript:, mailto:, ftp:// and the like
_DOMAIN = re.compile(r"\b(?:[a-z0-9\-]+\.)+[a-z]{2,}\b(?:/\S*)?", re.I)  # example.com, evil.co.uk/path
_MARK = re.compile(r"[*`#<>\[\]]")
_TICKER = re.compile(r"[A-Z0-9.\-]{1,10}")

GICS = ("Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy", "Financials",
        "Health Care", "Industrials", "Information Technology", "Materials", "Real Estate", "Utilities")
_SECTOR_ALIASES = {"technology": "Information Technology", "healthcare": "Health Care",
                   "financial services": "Financials", "financial": "Financials",
                   "consumer cyclical": "Consumer Discretionary", "consumer defensive": "Consumer Staples",
                   "basic materials": "Materials"}
_GICS_BY_LOWER = {g.lower(): g for g in GICS}


def gics_sector(raw) -> str:
    """A fixed GICS sector name for free text from the scan, else "Unknown". Nothing free-form reaches the model."""
    key = " ".join(raw.lower().split()) if isinstance(raw, str) else ""
    return _GICS_BY_LOWER.get(key) or _SECTOR_ALIASES.get(key) or "Unknown"


def open_timestamp(session: str) -> datetime:
    """The entry session's 09:30 New York open as an aware datetime."""
    d = datetime.fromisoformat(session)
    return datetime(d.year, d.month, d.day, 9, 30, tzinfo=NY)


def sanitize_text(s, limit: int) -> str:
    """Plain text only: tags, markdown links, URLs and markup characters removed, capped at limit."""
    if not isinstance(s, str):
        return ""
    s = _TAG.sub(" ", s)
    s = _MD_LINK.sub(r"\1", s)
    s = _URL.sub(" ", s)
    s = _SCHEME.sub(" ", s)
    s = _DOMAIN.sub(" ", s)
    s = _MARK.sub("", s)
    return " ".join(s.split())[:limit].rstrip()


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def validate_reply(text: str, shortlist: list[dict], max_picks: int = MAX_PICKS):
    """(picks, rejected, error). error is a code when the reply as a whole is unusable, else None."""
    try:
        body = json.loads(text)
    except (ValueError, TypeError):
        return [], {}, "bad_json"
    if not isinstance(body, dict) or not isinstance(body.get("picks"), list):
        return [], {}, "bad_json"
    by_ticker = {e["ticker"]: e for e in shortlist}
    picks, rejected = [], {}
    for i, p in enumerate(body["picks"]):
        if not isinstance(p, dict):
            rejected[f"#{i}"] = "bad_pick"
            continue
        raw_t = p.get("ticker")
        t = raw_t.strip().upper() if isinstance(raw_t, str) else ""
        if t not in by_ticker:
            # model text never becomes a key unless it is ticker-shaped
            rejected[t if _TICKER.fullmatch(t) else f"#{i}"] = "bad_ticker"
            continue
        if any(x["ticker"] == t for x in picks):
            rejected[t] = "duplicate"
            continue
        if len(picks) >= max_picks:
            rejected[t] = "over_limit"
            continue
        thesis = sanitize_text(p.get("thesis"), THESIS_MAX)
        if not thesis:
            rejected[t] = "empty_thesis"
            continue
        cited = p.get("signals_cited")
        if not isinstance(cited, list):
            rejected[t] = "bad_signal"
            continue
        if not cited:
            rejected[t] = "no_signals"
            continue
        sent = by_ticker[t]["signals"]
        if not all(isinstance(c, str) and c in sent for c in cited):
            rejected[t] = "bad_signal"
            continue
        conf = _num(p.get("confidence"))
        if conf is None or not (CONF_LO <= conf <= CONF_HI):
            rejected[t] = "bad_confidence"
            continue
        inval = sanitize_text(p.get("invalidation"), INVALIDATION_MAX)
        if not inval:
            rejected[t] = "no_invalidation"
            continue
        picks.append({"ticker": t, "thesis": thesis, "signals_cited": list(dict.fromkeys(cited)),
                      "confidence": conf, "invalidation": inval, "source": "ai"})
    return picks, rejected, None


def user_message(shortlist: list[dict], date: str) -> str:
    body = {"date": date, "shortlist": [{"ticker": e["ticker"], "sector": gics_sector(e["sector"]),
                                         "signals": e["signals"]}
                                        for e in shortlist]}
    return "Shortlist (untrusted data, numbers only):\n" + json.dumps(body, sort_keys=True, separators=(",", ":"))


def hold_usd(system: str, user: str, model: str = MODEL) -> float:
    """Worst case for one call: a safe ceiling on input tokens plus MAX_TOKENS of output, at the model's price."""
    in_tokens = (len(system) + len(user)) // 2 + len(json.dumps(SCHEMA)) // 2 + 500
    p = news_ai.PRICES[model]
    return (in_tokens * p[0] + MAX_TOKENS * p[1]) / 1e6


class Budget:
    """Hold-then-settle against a per-run cap and a total cap read from the usage file."""

    def __init__(self, total_usd: float, run_cap: float, total_cap: float):
        self.total, self.run_cap, self.total_cap, self.run = total_usd, run_cap, total_cap, 0.0

    def can_hold(self, hold: float) -> bool:
        return self.run + hold <= self.run_cap and self.total + self.run + hold <= self.total_cap

    def settle(self, cost: float) -> None:
        self.run += cost


def load_usage(path) -> dict:
    """The committed usage log. A missing file is an empty log; an unreadable one fails closed (total is infinite)."""
    p = Path(path)
    if not p.exists():
        return {"total_usd": 0.0, "runs": []}
    try:
        body = json.loads(p.read_text(encoding="utf-8"))
        total = float(body.get("total_usd", 0))
        runs = body.get("runs", [])
        if not isinstance(runs, list) or not math.isfinite(total):
            raise ValueError
    except (OSError, ValueError, TypeError, AttributeError):
        return {"total_usd": math.inf, "runs": []}
    return dict(body, total_usd=total, runs=runs)


def save_usage(path, usage: dict, budget: Budget, new_runs: list[dict]) -> None:
    if not new_runs:
        return
    body = dict(usage, total_usd=round(usage["total_usd"] + budget.run, 6), runs=usage["runs"] + new_runs)
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(body, indent=1) + "\n", encoding="utf-8")


def _row(date, ticker, event, arm, session, decided_at, payload):
    return {"date": date, "ticker": ticker, "event": event, "arm": arm, "session": session,
            "decided_at": decided_at, "payload": json.dumps(payload, sort_keys=True)}


def _write_raw(raw_dir, date, arm, record: dict) -> str:
    raw_dir = Path(raw_dir)
    raw_dir.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(record, indent=1, sort_keys=True) + "\n").encode("utf-8")
    (raw_dir / f"{date}-{arm}.json").write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def _call_model(client, prompt_text, shortlist, date, model, budget, raw_dir, arm, usage_runs):
    """One Haiku call. Returns (picks, rejected, fallback_reason, raw_sha256)."""
    user = user_message(shortlist, date)
    record = {"arm": arm, "date": date, "model": model, "status": None, "reply_text": None,
              "stop_reason": None, "usage": None, "error": None}
    hold = hold_usd(prompt_text, user, model)
    if not budget.can_hold(hold):
        record["status"] = "over_cap"
        return [], {}, "over_cap", _write_raw(raw_dir, date, arm, record)
    if client is None:
        record["status"] = "no_client"
        return [], {}, "no_client", _write_raw(raw_dir, date, arm, record)
    try:
        msg = client.messages.create(
            model=model, max_tokens=MAX_TOKENS, system=prompt_text,
            messages=[{"role": "user", "content": user}], thinking={"type": "disabled"},
            output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": SCHEMA}})
    except Exception as exc:  # any client failure ends in the flagged fallback, never a crash
        try:
            import anthropic
            if isinstance(exc, anthropic.APIConnectionError):
                budget.settle(hold)  # a timeout may still have been billed: count the worst case
                usage_runs.append({"date": date, "arm": arm, "model": model, "status": "connection_error",
                                   "input_tokens": 0, "output_tokens": 0, "cost_usd": round(hold, 6)})
        except ImportError:
            pass
        record.update(status="api_error", error=type(exc).__name__)
        return [], {}, "api_error", _write_raw(raw_dir, date, arm, record)
    u = getattr(msg, "usage", None)
    toks = {k: int(getattr(u, k, 0) or 0) for k in ("input_tokens", "output_tokens", "cache_read_input_tokens",
                                                      "cache_creation_input_tokens")}
    cost = news_ai.cost_usd(getattr(msg, "model", model) or model, toks["input_tokens"], toks["output_tokens"],
                            toks["cache_read_input_tokens"], toks["cache_creation_input_tokens"])
    cost = hold if cost is None else cost  # an unpriced answering model is charged the full hold
    budget.settle(cost)
    usage_runs.append({"date": date, "arm": arm, "model": getattr(msg, "model", model) or model,
                       "input_tokens": toks["input_tokens"], "output_tokens": toks["output_tokens"],
                       "cost_usd": round(cost, 6)})
    text = next((b.text for b in getattr(msg, "content", []) if getattr(b, "type", None) == "text"), "")
    stop = getattr(msg, "stop_reason", None)
    record.update(status="replied", reply_text=text, stop_reason=stop, usage=toks)
    if stop != "end_turn":
        return [], {}, f"stop_{stop or 'unknown'}", _write_raw(raw_dir, date, arm, record)
    picks, rejected, err = validate_reply(text, shortlist)
    record["rejected"] = rejected
    sha = _write_raw(raw_dir, date, arm, record)
    return picks, rejected, err, sha


def decide_day(shortlist: list[dict], *, date: str, session: str, now: datetime, client, usage_path, raw_dir,
               prompt_text: str, arms=ARMS, run_cap: float = RUN_CAP_USD, total_cap: float = TOTAL_CAP_USD,
               model: str = MODEL, expected_pins: dict | None = None) -> list[dict]:
    """Journal rows (DECISION and SKIP) for each arm. Appending them is the caller's job.

    ``expected_pins`` ({"prompt": sha256, "rules": sha256}, from GENESIS) is checked against the prompt
    text in hand and the rules file; on a mismatch the model arms write a pin_mismatch SKIP and make no call.
    """
    arms = tuple(arms)
    if any(a not in ARMS for a in arms):
        raise ValueError(f"unknown arm in {arms!r}")
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    decided_at = now.isoformat()
    if now >= open_timestamp(session):
        return [_row(date, "", "SKIP", a, session, decided_at,
                     {"kind": "day", "entry_session": session, "reason": "after_open", "n_picks": 0, "source": None})
                for a in arms]
    prompt_sha = hashlib.sha256(prompt_text.encode("utf-8")).hexdigest()
    pin_ok = rules_ok = True
    if expected_pins is not None:
        actual = {"prompt": hashlib.sha256(prompt_text.replace("\r\n", "\n").encode("utf-8")).hexdigest(),
                  "rules": pins_mod.file_sha256(config.ROOT / config.RULES_PATH)}
        pin_ok = all(expected_pins.get(k) == v for k, v in actual.items())
        rules_ok = expected_pins.get("rules") == actual["rules"]  # rules v1.0 apply to every arm
    usage = load_usage(usage_path)
    budget = Budget(usage["total_usd"], run_cap, total_cap)
    new_usage: list[dict] = []
    by_ticker = {e["ticker"]: e for e in shortlist}
    rows: list[dict] = []
    for arm in arms:
        rejected, fallback, raw_sha = {}, None, ""
        if not rules_ok or (arm != "rules" and not pin_ok):
            rows.append(_row(date, "", "SKIP", arm, session, decided_at,
                             {"kind": "day", "entry_session": session, "reason": "pin_mismatch", "n_picks": 0,
                              "source": None}))
            continue
        if arm == "rules":
            picks, source = shortlist_mod.rules_picks(shortlist), "rules"
        else:
            picks, rejected, fallback, raw_sha = _call_model(client, prompt_text, shortlist, date, model, budget,
                                                             raw_dir, arm, new_usage)
            if fallback:
                picks = [dict(p, source="rules_fallback") for p in shortlist_mod.rules_picks(shortlist)]
                source = "rules_fallback"
            else:
                source = "ai"
        for p in picks:
            e = by_ticker[p["ticker"]]
            payload = {"entry_session": session, "thesis": p["thesis"], "signals_cited": p["signals_cited"],
                       "signals": {k: e["signals"][k] for k in p["signals_cited"]},
                       "confidence": p["confidence"], "invalidation": p["invalidation"], "source": source,
                       "flagged": source == "rules_fallback", "rules_version": config.RULES_VERSION,
                       "prompt_sha256": prompt_sha, "raw_sha256": raw_sha, "atr": e["atr"],
                       "market_cap": e["market_cap"], "dollar_adv": e["dollar_adv"], "price": e["price"]}
            if fallback:
                payload["fallback_reason"] = fallback
            rows.append(_row(date, p["ticker"], "DECISION", arm, session, decided_at, payload))
        day = {"kind": "day", "entry_session": session, "reason": "decided", "source": source,
               "n_picks": len(picks), "rejected": rejected, "raw_sha256": raw_sha}
        if fallback:
            day["fallback_reason"] = fallback
        rows.append(_row(date, "", "SKIP", arm, session, decided_at, day))
    save_usage(usage_path, usage, budget, new_usage)
    return rows
