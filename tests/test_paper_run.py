import hashlib
import json
from pathlib import Path

import pytest

from scanner.paper import config, journal, pins, run

ROOT = Path(__file__).resolve().parent.parent
NOW = "2026-12-08T22:00:00-05:00"
SESSION = "2026-12-09"
# A frozen scan. data/latest_scan.json is rewritten by every daily scan, so tests must never read it.
SCAN = str(ROOT / "tests/fixtures/paper_scan_2026-12-08.json")


def args(out, *extra):
    return ["--dry-run", "--out", str(out), "--now", NOW, "--session", SESSION, "--scan", SCAN, *extra]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    import anthropic

    def boom(*a, **k):
        raise AssertionError("dry run must never build a real client")

    monkeypatch.setattr(anthropic, "Anthropic", boom)


def test_dry_run_writes_valid_rows_for_three_arms(tmp_path):
    out = tmp_path / "dry"
    assert run.main(args(out)) == 0
    jpath = out / "journal.csv"
    assert journal.verify_file(jpath)["ok"]
    rows = journal.read(jpath)
    assert rows[0]["event"] == "GENESIS"
    pins_in_genesis = json.loads(rows[0]["payload"])["pins"]
    assert set(pins_in_genesis) == {"prompt", "rules", "bounds"}
    for arm in ("rules", "control", "learner"):
        d = [r for r in rows if r["event"] == "DECISION" and r["arm"] == arm]
        s = [r for r in rows if r["event"] == "SKIP" and r["arm"] == arm]
        assert 1 <= len(d) <= 10, arm
        assert len(s) == 1, arm
        assert all(r["session"] == SESSION for r in d + s)
    assert (out / "raw" / "2026-12-08-control.json").exists()
    assert (out / "raw" / "2026-12-08-learner.json").exists()
    assert not (out / "raw" / "2026-12-08-rules.json").exists()
    usage = json.loads((out / "ai_usage.json").read_text())
    assert usage["total_usd"] > 0


def test_dry_run_rerun_does_not_duplicate_rows(tmp_path):
    out = tmp_path / "dry"
    run.main(args(out))
    n = len(journal.read(out / "journal.csv"))
    usage = (out / "ai_usage.json").read_text()
    run.main(args(out))
    assert len(journal.read(out / "journal.csv")) == n
    assert (out / "ai_usage.json").read_text() == usage


def test_dry_run_after_the_open_writes_only_skips(tmp_path):
    out = tmp_path / "dry"
    run.main(["--dry-run", "--out", str(out), "--now", "2026-12-09T09:31:00-05:00", "--session", SESSION, "--scan", SCAN])
    rows = journal.read(out / "journal.csv")
    assert [r["event"] for r in rows] == ["GENESIS", "SKIP", "SKIP", "SKIP"]
    assert all(json.loads(r["payload"])["reason"] == "after_open" for r in rows[1:])


def test_dry_run_never_touches_the_committed_data(tmp_path):
    before = (ROOT / "data" / "paper" / "ai_usage.json").read_bytes()
    run.main(args(tmp_path / "dry"))
    assert (ROOT / "data" / "paper" / "ai_usage.json").read_bytes() == before
    assert not (ROOT / "data" / "paper" / "journal.csv").exists()


def test_default_dry_run_folder_is_paper_dryrun():
    assert config.DRYRUN_DIR == "data/paper-dryrun"


def test_pins_hash_the_three_files():
    p = pins.pin_hashes()
    assert set(p) == {"prompt", "rules", "bounds"}
    for key, rel in (("prompt", config.PROMPT_PATH), ("rules", config.RULES_PATH), ("bounds", config.BOUNDS_PATH)):
        assert p[key] == hashlib.sha256((ROOT / rel).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def test_pin_is_the_same_for_crlf_and_lf_copies(tmp_path):
    (tmp_path / "lf.txt").write_bytes(b"a\nb\n")
    (tmp_path / "crlf.txt").write_bytes(b"a\r\nb\r\n")
    assert pins.file_sha256(tmp_path / "lf.txt") == pins.file_sha256(tmp_path / "crlf.txt")


def test_pins_change_when_a_file_changes(tmp_path):
    for rel in (config.PROMPT_PATH, config.RULES_PATH, config.BOUNDS_PATH):
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((ROOT / rel).read_bytes())
    a = pins.pin_hashes(tmp_path)
    (tmp_path / config.BOUNDS_PATH).write_text("{}")
    b = pins.pin_hashes(tmp_path)
    assert a["prompt"] == b["prompt"] and a["rules"] == b["rules"] and a["bounds"] != b["bounds"]


def test_rules_v1_json_matches_config_constants():
    r = json.loads((ROOT / config.RULES_PATH).read_text(encoding="utf-8"))
    assert r["version"] == "1.0"
    assert r["stop_atr"] == config.STOP_ATR and r["target_atr"] == config.TARGET_ATR
    assert r["max_hold"] == config.MAX_HOLD and r["weight"] == config.WEIGHT
    assert r["max_new_per_session"] == config.MAX_NEW_PER_SESSION and r["sessions"] == config.SESSIONS
    assert r["shortlist_size"] == config.SHORTLIST_SIZE and r["max_per_sector"] == config.MAX_PER_SECTOR
    assert r["cost_bps_liquid"] == config.COST_BPS_LIQUID and r["cost_bps_other"] == config.COST_BPS_OTHER


def test_bounds_json_has_ranges_around_each_default():
    b = json.loads((ROOT / config.BOUNDS_PATH).read_text(encoding="utf-8"))
    assert b["policy"]["max_changes_per_reflection"] == 2
    assert b["policy"]["min_closed_trades_per_change"] == 40
    for name, k in b["knobs"].items():
        assert k["min"] <= k["default"] <= k["max"] and k["step"] > 0, name


def test_committed_usage_file_starts_empty():
    u = json.loads((ROOT / config.USAGE_PATH).read_text(encoding="utf-8"))
    assert u["total_usd"] == 0 and u["runs"] == []


# ---- round 2 audit fixes: real mode ----

import shutil
from types import SimpleNamespace

FUTURE = "2099-01-05"  # a session far ahead so the real clock is always before its open


@pytest.fixture
def real_root(tmp_path, monkeypatch):
    for rel in (config.PROMPT_PATH, config.RULES_PATH, config.BOUNDS_PATH, config.USAGE_PATH):
        dest = tmp_path / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, dest)
    shutil.copyfile(SCAN, tmp_path / "data/latest_scan.json")
    monkeypatch.setattr(config, "ROOT", tmp_path)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    return tmp_path


def genesis(root, **payload):
    body = {"rules_version": config.RULES_VERSION, "model": "claude-haiku-5-5", "pins": pins.pin_hashes(root)}
    body.update(payload)
    journal.append(root / "data" / "paper" / "journal.csv",
                   [{"date": "2026-12-01", "ticker": "", "event": "GENESIS", "arm": "", "session": "",
                     "decided_at": "2026-12-01T00:00:00+00:00", "payload": json.dumps(body, sort_keys=True)}])


def fake_anthropic(monkeypatch, made):
    import anthropic

    def build(**kw):
        made.append(kw)
        return run.DryRunClient()

    monkeypatch.setattr(anthropic, "Anthropic", build)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")


def test_real_client_has_one_attempt_and_a_60_second_timeout(monkeypatch):
    made = []
    fake_anthropic(monkeypatch, made)
    run.build_client()
    assert made == [{"timeout": 60.0, "max_retries": 0}]


def test_real_mode_refuses_out_without_dry_run(real_root, tmp_path):
    genesis(real_root)
    with pytest.raises(SystemExit):
        run.main(["--out", str(tmp_path / "elsewhere"), "--session", FUTURE])
    assert not (tmp_path / "elsewhere").exists()


def test_real_mode_rejects_now(real_root):
    genesis(real_root)
    with pytest.raises(SystemExit):
        run.main(["--now", NOW, "--session", FUTURE])
    assert len(journal.read(real_root / "data/paper/journal.csv")) == 1


@pytest.mark.parametrize("session", ["2026-12-08", "2026-12-07"])
def test_real_mode_needs_a_session_after_the_scan_date(real_root, session):
    genesis(real_root)
    with pytest.raises(SystemExit):
        run.main(["--session", session])
    assert len(journal.read(real_root / "data/paper/journal.csv")) == 1


def test_real_mode_refuses_when_there_is_no_genesis_row(real_root):
    with pytest.raises(SystemExit):
        run.main(["--session", FUTURE, "--bars", bars_file(real_root)])
    assert not (real_root / "data/paper/journal.csv").exists()


def _no_api(monkeypatch):
    import anthropic

    def boom(**kw):
        raise AssertionError("API client must not be built")

    monkeypatch.setattr(anthropic, "Anthropic", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")


def test_real_mode_refuses_a_genesis_row_with_empty_pins(real_root, monkeypatch):
    genesis(real_root, pins={})
    _no_api(monkeypatch)
    with pytest.raises(SystemExit):
        run.main(["--session", FUTURE, "--bars", bars_file(real_root)])
    assert len(journal.read(real_root / "data/paper/journal.csv")) == 1
    assert not (real_root / config.RAW_DIR).exists()


def test_real_mode_refuses_a_genesis_row_with_no_pins_key(real_root, monkeypatch):
    genesis(real_root)
    jp = real_root / "data/paper/journal.csv"
    jp.unlink()
    body = {"rules_version": config.RULES_VERSION, "model": "claude-haiku-5-5"}
    journal.append(jp, [{"date": "2026-12-01", "ticker": "", "event": "GENESIS", "arm": "", "session": "",
                         "decided_at": "2026-12-01T00:00:00+00:00", "payload": json.dumps(body, sort_keys=True)}])
    _no_api(monkeypatch)
    with pytest.raises(SystemExit):
        run.main(["--session", FUTURE, "--bars", bars_file(real_root)])
    assert len(journal.read(jp)) == 1
    assert not (real_root / config.RAW_DIR).exists()


def bars_file(root, vol=10_000_000, drop=()):
    """A --bars JSON covering every ticker of the copied scan: 30 flat bars ending on the scan date."""
    from datetime import date, timedelta
    scan = json.loads((root / "data/latest_scan.json").read_text())
    end = date.fromisoformat(scan["date"])
    rows = [[(end - timedelta(days=29 - i)).isoformat(), 50.0, 51.0, 49.0, 50.0, vol] for i in range(30)]
    p = root / "bars.json"
    p.write_text(json.dumps({r["ticker"]: rows for r in scan["table"] if r["ticker"] not in drop}))
    return str(p)


def test_real_mode_errors_without_bars(real_root, monkeypatch):
    genesis(real_root)
    _no_api(monkeypatch)
    with pytest.raises(SystemExit):
        run.main(["--session", FUTURE])
    assert len(journal.read(real_root / "data/paper/journal.csv")) == 1
    assert not (real_root / config.RAW_DIR).exists()


def test_real_mode_with_bars_uses_real_atr_and_adv(real_root, monkeypatch):
    genesis(real_root)
    fake_anthropic(monkeypatch, [])
    seen = {}
    real = run.shortlist.build_shortlist

    def spy(scan, *a, **kw):
        out = real(scan, *a, **kw)
        seen.update(kw, got=out)
        return out

    monkeypatch.setattr(run.shortlist, "build_shortlist", spy)
    assert run.main(["--session", FUTURE, "--bars", bars_file(real_root)]) == 0
    assert seen["as_of"] == "2026-12-08" and isinstance(seen["bars"], dict)
    assert seen["got"] and all(e["atr"] == 2.0 and e["dollar_adv"] == 5e8 for e in seen["got"])


def test_real_mode_bars_with_low_volume_leave_no_names_to_pick(real_root, monkeypatch):
    genesis(real_root)
    fake_anthropic(monkeypatch, [])
    run.main(["--session", FUTURE, "--bars", bars_file(real_root, vol=1)])
    rows = journal.read(real_root / "data/paper/journal.csv")
    assert [r for r in rows if r["event"] == "DECISION" and r["arm"] == "rules"] == []


def test_dry_run_may_omit_bars_and_may_pass_them(tmp_path, real_root):
    assert run.main(args(tmp_path / "a")) == 0
    assert run.main(args(tmp_path / "b", "--bars", bars_file(real_root))) == 0


@pytest.mark.parametrize("body", ["null", "[]", "{}"])
def test_real_mode_rejects_a_bars_file_that_is_not_a_non_empty_object(real_root, monkeypatch, body):
    genesis(real_root)
    _no_api(monkeypatch)
    (real_root / "bad.json").write_text(body)
    with pytest.raises(SystemExit) as e:
        run.main(["--session", FUTURE, "--bars", str(real_root / "bad.json")])
    assert e.value.code == 2
    assert len(journal.read(real_root / "data/paper/journal.csv")) == 1


@pytest.mark.parametrize("body", ["null", "[]"])
def test_dry_run_rejects_a_bars_file_that_is_not_an_object(tmp_path, real_root, body):
    (real_root / "bad.json").write_text(body)
    with pytest.raises(SystemExit) as e:
        run.main(args(tmp_path / "x", "--bars", str(real_root / "bad.json")))
    assert e.value.code == 2


def test_default_entry_session_is_the_next_nyse_session(tmp_path):
    out = tmp_path / "dry"
    run.main(["--dry-run", "--out", str(out), "--now", NOW, "--scan", SCAN])
    rows = journal.read(out / "journal.csv")
    assert {r["session"] for r in rows if r["event"] in ("DECISION", "SKIP")} == {"2026-12-09"}


def test_real_mode_rules_pin_mismatch_skips_every_arm(real_root, monkeypatch):
    genesis(real_root)
    with (real_root / config.RULES_PATH).open("a", encoding="utf-8") as f:
        f.write("\nan edited rule, untrusted\n")
    fake_anthropic(monkeypatch, [])
    assert run.main(["--session", FUTURE, "--bars", bars_file(real_root)]) == 0
    rows = journal.read(real_root / "data/paper/journal.csv")
    assert [r for r in rows if r["event"] == "DECISION"] == []
    skips = {r["arm"]: json.loads(r["payload"]) for r in rows if r["event"] == "SKIP"}
    assert set(skips) == {"rules", "control", "learner"}
    assert all(s["reason"] == "pin_mismatch" for s in skips.values())


def test_real_mode_refuses_a_dry_run_genesis_row(real_root):
    genesis(real_root, dry_run=True)
    with pytest.raises(SystemExit):
        run.main(["--session", FUTURE, "--bars", bars_file(real_root)])
    assert len(journal.read(real_root / "data/paper/journal.csv")) == 1


def test_real_mode_uses_the_committed_usage_file_and_raw_folder(real_root, monkeypatch):
    genesis(real_root)
    fake_anthropic(monkeypatch, [])
    assert run.main(["--session", FUTURE, "--bars", bars_file(real_root)]) == 0
    usage = json.loads((real_root / config.USAGE_PATH).read_text())
    assert usage["total_usd"] > 0 and len(usage["runs"]) == 2
    assert (real_root / config.RAW_DIR / "2026-12-08-control.json").exists()
    assert not (real_root / "data" / "paper-dryrun").exists()


def test_real_mode_total_cap_comes_from_the_committed_usage_file(real_root, monkeypatch):
    genesis(real_root)
    (real_root / config.USAGE_PATH).write_text(json.dumps({"total_usd": 14.9999, "runs": []}))
    made = []
    fake_anthropic(monkeypatch, made)
    run.main(["--session", FUTURE, "--bars", bars_file(real_root)])
    rows = journal.read(real_root / "data/paper/journal.csv")
    flagged = [json.loads(r["payload"]).get("fallback_reason") for r in rows if r["event"] == "DECISION"
               and r["arm"] == "control"]
    assert set(flagged) == {"over_cap"}


def test_real_mode_pin_mismatch_skips_the_model_arms(real_root, monkeypatch):
    genesis(real_root)
    (real_root / config.PROMPT_PATH).write_text("an edited prompt, untrusted", encoding="utf-8")
    fake_anthropic(monkeypatch, [])
    assert run.main(["--session", FUTURE, "--bars", bars_file(real_root)]) == 0
    rows = journal.read(real_root / "data/paper/journal.csv")
    skips = {r["arm"]: json.loads(r["payload"]) for r in rows if r["event"] == "SKIP"}
    assert skips["control"]["reason"] == "pin_mismatch" and skips["learner"]["reason"] == "pin_mismatch"
    assert skips["rules"]["reason"] == "decided"
