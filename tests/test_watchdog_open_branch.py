"""need_scan tolerates a same-day open bot branch (its PR is waiting to merge) so a second scan is not started."""
import subprocess
from datetime import date, datetime, timezone

from scanner import watchdog


def utc(y, m, d, h=0, mi=0):
    return datetime(y, m, d, h, mi, tzinfo=timezone.utc)


NOW = utc(2026, 10, 30, 21, 30)  # newest closed session is 2026-10-30


def test_open_branch_for_the_market_date_means_no_scan_needed():
    asked = []

    def exists(d):
        asked.append(d)
        return True

    assert watchdog.need_scan([date(2026, 10, 29)], NOW, branch_exists=exists) is False
    assert asked == [date(2026, 10, 30)]


def test_no_open_branch_still_needs_a_scan():
    assert watchdog.need_scan([date(2026, 10, 29)], NOW, branch_exists=lambda d: False) is True


def test_branch_is_not_checked_when_the_scan_is_already_in():
    def boom(d):
        raise AssertionError("must not ask")

    assert watchdog.need_scan([date(2026, 10, 30)], NOW, branch_exists=boom) is False


def test_default_behaviour_is_unchanged_without_a_checker():
    assert watchdog.need_scan([date(2026, 10, 29)], NOW) is True


class Done:
    def __init__(self, rc, out=""):
        self.returncode, self.stdout = rc, out


def test_remote_branch_exists_reads_ls_remote_output():
    calls = []

    def run(cmd, **kw):
        calls.append(cmd)
        return Done(0, "abc123\trefs/heads/bot/daily-scan-2026-10-30\n")

    assert watchdog.remote_branch_exists(date(2026, 10, 30), run=run) is True
    assert calls == [["git", "ls-remote", "--heads", "origin", "bot/daily-scan-2026-10-30"]]
    assert watchdog.remote_branch_exists(date(2026, 10, 30), run=lambda c, **k: Done(0, "")) is False


def test_remote_branch_exists_failure_never_blocks_a_scan():
    assert watchdog.remote_branch_exists(date(2026, 10, 30), run=lambda c, **k: Done(128, "")) is False

    def raises(c, **k):
        raise subprocess.TimeoutExpired(c, 1)

    assert watchdog.remote_branch_exists(date(2026, 10, 30), run=raises) is False

    def missing(c, **k):
        raise FileNotFoundError("git")

    assert watchdog.remote_branch_exists(date(2026, 10, 30), run=missing) is False


def test_cli_need_scan_uses_the_open_branch(tmp_path, monkeypatch):
    out = tmp_path / "gh_out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda repo=watchdog.ROOT: [date(2026, 10, 29)])
    monkeypatch.setattr(watchdog, "_now", lambda: NOW)
    # the CLI asks for an open pull request, not a bare branch (tests/test_watchdog_abandoned_branch.py)
    monkeypatch.setattr(watchdog, "pending_pull_request", lambda d, run=None: True)
    assert watchdog.main(["--need-scan"]) == 0
    assert out.read_text().strip().endswith("need=false")
    monkeypatch.setattr(watchdog, "pending_pull_request", lambda d, run=None: False)
    assert watchdog.main(["--need-scan"]) == 0
    assert out.read_text().strip().endswith("need=true")
