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
if [ "$1 $2" = "rev-parse HEAD" ]; then echo "deadbeef1234"; exit 0; fi
if [ -n "${GIT_FAIL_FIRST:-}" ] && [ ! -e "$STUB_DIR/git_failed_once" ]; then
  : > "$STUB_DIR/git_failed_once"
  exit 1
fi
exit 0
"""

GH_STUB = """#!/usr/bin/env bash
echo "gh $*" >> "$STUB_LOG"
if [ "$1 $2" = "pr list" ]; then
  if [ -n "${GH_LIST_JSON:-}" ]; then  # like gh: only the fields asked for with --json, then the --jq filter
    while [ $# -gt 0 ]; do case "$1" in --json) fields="$2"; shift;; --jq) filter="$2"; shift;; esac; shift; done
    printf '%s' "$GH_LIST_JSON" | jq -c --arg f "$fields" 'map(with_entries(select(.key as $k | $f | split(",") | index($k))))' | jq -r "$filter"
    exit
  fi
  if [ -e "$STUB_DIR/created" ]; then printf '%s' "${GH_LIST_AFTER_CREATE:-}"; else printf '%s' "${GH_LIST_OUT:-}"; fi
  exit 0
fi
if [ "$1 $2" = "pr create" ]; then
  if [ -n "${GH_CREATE_FAIL:-}" ]; then echo "blocked" >&2; exit 1; fi
  : > "$STUB_DIR/created"; exit 0
fi
if [ "$1 $2" = "pr merge" ] && [ -n "${GH_MERGE_FAIL:-}" ]; then echo "not mergeable" >&2; exit 1; fi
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


def merges(calls):
    return [c for c in calls if c.startswith("gh pr merge")]


def test_without_merge_env_nothing_is_merged():
    r, calls = run_script(base(GH_LIST_OUT="57"))
    assert r.returncode == 0, r.stderr
    assert merges(calls) == []


def test_merge_after_update_squashes_deletes_branch_and_pins_head():
    r, calls = run_script(base(GH_LIST_OUT="57", MERGE="1", FORCE="1"))
    assert r.returncode == 0, r.stderr
    m = merges(calls)
    assert len(m) == 1
    assert m[0].startswith("gh pr merge 57 ")
    assert "--squash" in m[0] and "--delete-branch" in m[0] and "--match-head-commit deadbeef1234" in m[0]
    assert calls.index(m[0]) > max(i for i, c in enumerate(calls) if c.startswith("gh pr edit"))
    assert calls.index(m[0]) > max(i for i, c in enumerate(calls) if c.startswith("git push"))


def test_merge_after_create_resolves_the_new_pr_number():
    r, calls = run_script(base(GH_LIST_OUT="", GH_LIST_AFTER_CREATE="61", MERGE="1"))
    assert r.returncode == 0, r.stderr
    assert any(c.startswith("gh pr create") for c in calls)
    assert merges(calls) and merges(calls)[0].startswith("gh pr merge 61 ")


def test_merge_failure_is_loud():
    r, _ = run_script(base(GH_LIST_OUT="57", MERGE="1", GH_MERGE_FAIL="1"))
    assert r.returncode != 0
    assert "::error::" in r.stdout + r.stderr


def test_merge_with_unresolvable_pr_number_fails():
    r, calls = run_script(base(GH_LIST_OUT="", GH_LIST_AFTER_CREATE="", MERGE="1"))
    assert r.returncode != 0
    assert "::error::" in r.stdout + r.stderr
    assert merges(calls) == []


def test_merge_uses_repo_flag_when_github_repository_is_set():
    _, calls = run_script(base(GH_LIST_OUT="57", MERGE="1", GITHUB_REPOSITORY="o/r"))
    assert "-R o/r" in merges(calls)[0]


def test_merge_only_mode_pushes_nothing_and_merges_the_branch_pr():
    r, calls = run_script(base(GH_LIST_OUT="57", MERGE_ONLY="1", TITLE=""))
    assert r.returncode == 0, r.stderr
    assert not any(c.startswith("git push") or c.startswith("gh pr create") or c.startswith("gh pr edit") for c in calls)
    m = merges(calls)
    assert len(m) == 1 and m[0].startswith("gh pr merge 57 ")
    assert "--squash" in m[0] and "--delete-branch" in m[0] and "--match-head-commit deadbeef1234" in m[0]


def test_merge_only_mode_fails_when_no_open_pr():
    r, calls = run_script(base(GH_LIST_OUT="", MERGE_ONLY="1", TITLE=""))
    assert r.returncode != 0 and "::error::" in r.stdout + r.stderr
    assert merges(calls) == []


def test_merge_only_mode_still_rejects_a_bad_branch():
    r, calls = run_script(base(BRANCH="main", MERGE_ONLY="1", TITLE=""))
    assert r.returncode != 0 and calls == []


def test_merge_only_failure_is_loud():
    r, _ = run_script(base(GH_LIST_OUT="57", MERGE_ONLY="1", TITLE="", GH_MERGE_FAIL="1"))
    assert r.returncode != 0 and "::error::" in r.stdout + r.stderr


OURS = '{"number": 57, "isCrossRepository": false}'
STRANGER = '{"number": 99, "isCrossRepository": true}'  # a fork's pull request from a branch with the same name


@pytest.mark.skipif(shutil.which("jq") is None, reason="jq not available")
@pytest.mark.parametrize("open_prs, picked", [("", None), (OURS, "57"), (STRANGER, None),
                                              (f"{STRANGER}, {OURS}", "57"), (f"{OURS}, {STRANGER}", "57")])
def test_only_a_pull_request_of_our_own_repository_is_merged_or_edited(open_prs, picked):
    r, calls = run_script(base(GH_LIST_JSON=f"[{open_prs}]", MERGE_ONLY="1"))
    assert [c.split()[3] for c in merges(calls)] == ([picked] if picked else [])
    assert (r.returncode == 0) is bool(picked)
    _, calls = run_script(base(GH_LIST_JSON=f"[{open_prs}]"))
    assert [c.split()[3] for c in calls if c.startswith("gh pr edit")] == ([picked] if picked else [])
    assert any(c.startswith("gh pr create") for c in calls) is not bool(picked)
