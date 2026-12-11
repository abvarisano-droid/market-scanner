"""scripts/ci_open_pr.sh: push a bot branch and open or update its PR, using stubbed git and gh."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _bash():
    git_bash = Path("C:/Program Files/Git/usr/bin/bash.exe")
    if os.name == "nt" and git_bash.exists():
        return str(git_bash)
    return shutil.which("bash")


BASH = _bash()
pytestmark = pytest.mark.skipif(BASH is None, reason="bash not available")

GIT_STUB = """#!/usr/bin/env bash
echo "git $*" >> "$STUB_LOG"
if [ -n "${GIT_FAIL_FIRST:-}" ] && [ ! -e "$STUB_DIR/git_failed_once" ]; then
  : > "$STUB_DIR/git_failed_once"
  exit 1
fi
exit 0
"""

GH_STUB = """#!/usr/bin/env bash
echo "gh $*" >> "$STUB_LOG"
if [ "$1 $2" = "pr list" ]; then printf '%s' "${GH_LIST_OUT:-}"; exit 0; fi
if [ "$1 $2" = "pr create" ] && [ -n "${GH_CREATE_FAIL:-}" ]; then echo "blocked" >&2; exit 1; fi
exit 0
"""


def run_script(extra_env):
    with tempfile.TemporaryDirectory() as d:
        stub = Path(d)
        for name, body in (("git", GIT_STUB), ("gh", GH_STUB)):
            p = stub / name
            p.write_text(body, newline="\n")
            p.chmod(0o755)
        log = stub / "calls.log"
        env = dict(os.environ)
        env.update({"PATH": str(stub) + os.pathsep + env["PATH"], "STUB_LOG": str(log), "STUB_DIR": str(stub),
                    "GH_TOKEN": "x", "PUSH_RETRY_SLEEP": "0"})
        env.update(extra_env)
        r = subprocess.run([BASH, "scripts/ci_open_pr.sh"], cwd=ROOT, env=env, capture_output=True, text=True)
        calls = log.read_text().splitlines() if log.exists() else []
        return r, calls


def base(**kw):
    e = {"BRANCH": "bot/daily-scan-2026-12-10", "TITLE": "Daily scan 2026-12-10", "BODY": "Automated."}
    e.update(kw)
    return e


@pytest.mark.parametrize("bad", ["main", "feature/x", "bot/", "bot/Upper", "bot/a b", "bot/a;rm", "bot/$(x)", "x/bot/a"])
def test_bad_branch_rejected_without_any_call(bad):
    r, calls = run_script(base(BRANCH=bad))
    assert r.returncode != 0
    assert calls == []


def test_creates_pr_when_none_open():
    r, calls = run_script(base(GH_LIST_OUT=""))
    assert r.returncode == 0, r.stderr
    assert "git push origin HEAD:refs/heads/bot/daily-scan-2026-12-10" in calls
    assert any(c.startswith("gh pr create") and "--head bot/daily-scan-2026-12-10" in c and "--base main" in c
               and "--title Daily scan 2026-12-10" in c for c in calls)
    assert not any(c.startswith("gh pr edit") for c in calls)


def test_edits_pr_when_one_is_open():
    r, calls = run_script(base(GH_LIST_OUT="57"))
    assert r.returncode == 0, r.stderr
    assert any(c.startswith("gh pr edit 57") and "--title Daily scan 2026-12-10" in c for c in calls)
    assert not any(c.startswith("gh pr create") for c in calls)


def test_force_flag_controls_force_push():
    _, plain = run_script(base())
    _, forced = run_script(base(FORCE="1"))
    assert not any("--force" in c for c in plain if c.startswith("git push"))
    assert any(c.startswith("git push --force") for c in forced)


def test_no_pull_or_rebase_ever():
    _, calls = run_script(base(FORCE="1"))
    assert not any(" pull" in c or "rebase" in c for c in calls)


def test_push_retries_once_then_succeeds():
    r, calls = run_script(base(GIT_FAIL_FIRST="1"))
    assert r.returncode == 0, r.stderr
    assert len([c for c in calls if c.startswith("git push")]) == 2


def test_create_failure_names_the_repo_setting():
    r, _ = run_script(base(GH_CREATE_FAIL="1"))
    assert r.returncode == 1
    assert "::error::" in r.stdout + r.stderr
    assert "Allow GitHub Actions to create and approve pull requests" in r.stdout + r.stderr
