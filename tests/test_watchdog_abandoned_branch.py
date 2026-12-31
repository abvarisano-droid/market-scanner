"""Owner check 2026-12-31: a run that pushed bot/daily-scan-<date> but failed before its pull request was opened
left a branch with no PR. The gate took that branch for a pending PR and blocked every backup scan for the date.
Only an open pull request may stand for the scan; a branch alone is abandoned and the backup scan runs."""
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from scanner import watchdog

NOW = datetime(2026, 10, 30, 21, 30, tzinfo=timezone.utc)  # newest closed session is 2026-10-30
D = date(2026, 10, 30)


class Done:
    def __init__(self, rc, out=""):
        self.returncode, self.stdout = rc, out


def fake(branch: bool, pr: str | None):
    """git ls-remote answers per `branch`; gh pr list prints `pr` (None: gh fails)."""
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        if cmd[0] == "git":
            return Done(0, "abc\trefs/heads/bot/daily-scan-2026-10-30\n" if branch else "")
        if pr is None:
            raise FileNotFoundError("gh")
        return Done(0, pr)
    return run, calls


def test_branch_with_open_pr_is_pending():
    run, calls = fake(True, "17\n")
    assert watchdog.scan_branch_state(D, run=run) == "pending"
    assert calls[1][:3] == ["gh", "pr", "list"]
    assert "bot/daily-scan-2026-10-30" in calls[1] and "open" in calls[1]


def test_branch_without_pr_is_abandoned():
    run, _ = fake(True, "")
    assert watchdog.scan_branch_state(D, run=run) == "abandoned"


def test_no_branch_is_none_and_gh_is_not_asked():
    run, calls = fake(False, "17\n")
    assert watchdog.scan_branch_state(D, run=run) == "none"
    assert len(calls) == 1


def test_failed_pr_lookup_never_blocks_a_scan():
    run, _ = fake(True, None)
    assert watchdog.scan_branch_state(D, run=run) == "abandoned"
    assert watchdog.pending_pull_request(D, run=run) is False


def test_cli_runs_the_backup_scan_over_an_abandoned_branch(tmp_path, monkeypatch):
    out = tmp_path / "gh_out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda repo=watchdog.ROOT: [date(2026, 10, 29)])
    monkeypatch.setattr(watchdog, "_now", lambda: NOW)
    run, _ = fake(True, "")
    monkeypatch.setattr(watchdog.subprocess, "run", run)
    assert watchdog.main(["--need-scan"]) == 0
    assert out.read_text().strip().endswith("need=true")
    run, _ = fake(True, "17\n")
    monkeypatch.setattr(watchdog.subprocess, "run", run)
    assert watchdog.main(["--need-scan"]) == 0
    assert out.read_text().strip().endswith("need=false")


def test_gate_can_read_pull_requests_and_never_overlaps_a_scan():
    doc = yaml.safe_load((Path(__file__).parent.parent / ".github" / "workflows" / "daily-scan.yml").read_text())
    gate = doc["jobs"]["gate"]
    assert gate["permissions"].get("pull-requests") == "read"
    step = next(s for s in gate["steps"] if s.get("id") == "check")
    assert step["env"]["GH_TOKEN"] == "${{ github.token }}"
    # The whole run (gate, scan, arb, kronos, land) is one workflow-level group, so a gate only ever looks at a
    # branch whose run has ended, and two scans never write at once.
    assert doc["concurrency"] == {"group": "daily-scan", "cancel-in-progress": False}


# Item 2: site/data/arb.json is optional. A malformed file must not stop the report or the catch-up request.
def _cli_report(tmp_path, monkeypatch, arb_text):
    root = tmp_path
    (root / "site" / "data").mkdir(parents=True)
    if arb_text is not None:
        f = root / "site" / "data" / "arb.json"
        f.write_bytes(arb_text) if isinstance(arb_text, bytes) else f.write_text(arb_text)
    out = root / "gh_out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(watchdog, "ROOT", root)
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda repo=None: [date(2026, 10, 28)])
    monkeypatch.setattr(watchdog, "_now", lambda: datetime(2026, 10, 30, 13, 7, tzinfo=timezone.utc))
    rc = watchdog.main([])
    import json
    return rc, json.loads((root / "site" / "data" / "watchdog.json").read_text()), out.read_text()


def test_malformed_arb_file_never_stops_the_report_or_the_catch_up(tmp_path, monkeypatch):
    for i, bad in enumerate(["{", "[1, 2]", '"text"', '{"as_of": "not a date"}', '{"as_of": 20261029}', b"\xff\xfe"]):
        rc, rep, gh = _cli_report(tmp_path / str(i), monkeypatch, bad)
        assert rep["arb"]["unreadable"] is True, bad
        assert rep["arb"]["stale"] is True
        assert rep["missed"] == ["2026-10-29"]
        assert "catch_up=true" in gh
        assert rc == 1  # the missed scan still fails the job, as before


def test_good_or_missing_arb_file_is_unchanged(tmp_path, monkeypatch):
    _, rep, _ = _cli_report(tmp_path / "a", monkeypatch, '{"as_of": "2026-10-29"}')
    assert rep["arb"] == {"as_of": "2026-10-29", "stale": False}
    _, rep, _ = _cli_report(tmp_path / "b", monkeypatch, None)
    assert "arb" not in rep


def test_fork_pr_with_same_head_is_not_pending():
    run, calls = fake(True, "")
    assert watchdog.scan_branch_state(D, run=run) == "abandoned"
    assert len(calls) == 2
    cmd = calls[1]
    assert "isCrossRepository" in cmd[cmd.index("--json") + 1].split(",")
    assert "map(select(.isCrossRepository == false)) | .[0].number" in cmd[cmd.index("--jq") + 1]


def test_transient_lookup_failure_retries_once():
    for error in (TimeoutError(), Done(1)):
        run, calls = fake(True, "17")

        def lookup(cmd, **kwargs):
            result = run(cmd, **kwargs)
            if len(calls) == 2:
                if isinstance(error, Exception):
                    raise error
                return error
            return result

        assert watchdog.scan_branch_state(D, run=lookup) == "pending"
        assert len(calls) == 3 and calls[1] == calls[2]


def test_two_lookup_failures_allow_backup():
    run, calls = fake(True, None)
    assert watchdog.scan_branch_state(D, run=run) == "abandoned"
    assert len(calls) == 3 and calls[1] == calls[2]
