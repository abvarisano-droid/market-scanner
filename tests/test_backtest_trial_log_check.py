"""scripts/check_trial_log.py: a trial log that was edited and sealed again must not pass against main. Offline."""
import subprocess

import pytest

from scanner import calllog
from scanner.backtest import trials
from scripts import check_trial_log

NOW = "2026-12-24T15:00:00Z"
LOG = "data/backtest/trials.csv"


@pytest.fixture
def repo(tmp_path):
    """A git repo whose first commit holds a log with one opening of the final period."""
    log = tmp_path / LOG
    trial = trials.open_idea(log, "r", NOW, {"rule": "r"})
    trials.add(log, trial, "FINAL_OPEN", "r", NOW, {"rule_key": "k"})
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", LOG)
    git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "log")
    return tmp_path


def git(where, *args):
    subprocess.run(["git", *args], cwd=where, check=True, capture_output=True)


def test_a_log_with_its_opening_removed_and_sealed_again_fails(repo):
    log = repo / LOG
    rows = calllog.read_raw(log, trials.COLS)
    calllog.write_sealed(log, [r for r in rows if r[2] != "FINAL_OPEN"], trials.COLS)
    assert trials.times_opened(trials.read(log)) == 0  # the seal itself sees nothing wrong
    assert any("removed" in p for p in check_trial_log.problems(repo, "HEAD"))


def test_an_untouched_or_longer_log_passes(repo):
    assert check_trial_log.problems(repo, "HEAD") == []
    trials.open_idea(repo / LOG, "r2", NOW, {"rule": "r2"})
    assert check_trial_log.problems(repo, "HEAD") == []


def test_a_deleted_or_broken_log_and_an_unknown_base_fail(repo):
    log = repo / LOG
    assert check_trial_log.problems(repo, "no-such-ref")
    log.write_text(log.read_text().replace("FINAL_OPEN", "RESULT"))
    assert any("does not verify" in p for p in check_trial_log.problems(repo, "HEAD"))
    log.unlink()
    assert any("removed" in p for p in check_trial_log.problems(repo, "HEAD"))


def test_a_base_without_a_log_yet_passes(repo):
    git(repo, "rm", "-q", "--cached", LOG)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "no log")
    assert check_trial_log.problems(repo, "HEAD") == []
