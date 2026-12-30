"""Bot PRs merge themselves: structure checks on the three bot workflows (parsed YAML, no network)."""
from pathlib import Path

import pytest
import yaml

WF = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def load(name):
    text = (WF / name).read_text(encoding="utf-8")
    return text, yaml.safe_load(text)


def steps_with(job, needle):
    return [s for s in job["steps"] if needle in s.get("run", "")]


def env_of(step):
    return {k: str(v) for k, v in (step.get("env") or {}).items()}


def checkout(job):
    return next(s for s in job["steps"] if str(s.get("uses", "")).startswith("actions/checkout@"))


def test_scan_arb_commit_steps_do_not_merge():
    _, doc = load("daily-scan.yml")
    for j in ("scan", "arb", "kronos-commit"):
        for s in steps_with(doc["jobs"][j], "ci_open_pr.sh"):
            assert "MERGE" not in env_of(s) and "MERGE=" not in s["run"], j


def test_land_job_merges_the_scan_pr_after_everything():
    text, doc = load("daily-scan.yml")
    land = doc["jobs"]["land"]
    assert set(land["needs"]) == {"scan", "arb", "kronos-forecast", "kronos-commit", "verify"}
    cond = land["if"]
    assert "always()" in cond and "needs.scan.outputs.branch != ''" in cond
    assert "needs.verify.result == 'success'" in cond
    assert land["permissions"] == {"contents": "write", "pull-requests": "write", "actions": "write"}
    assert land["concurrency"]["group"] == "scan-branch-${{ github.run_id }}"
    assert land["concurrency"]["cancel-in-progress"] is False
    co = checkout(land)
    # the tested commit, not the branch: a branch that moved after the tests is refused by --match-head-commit
    assert co["with"]["ref"] == "${{ needs.verify.outputs.sha }}" and co["with"]["persist-credentials"] is False
    (step,) = steps_with(land, "ci_open_pr.sh")
    assert "MERGE_ONLY=1" in step["run"] and env_of(step)["BRANCH"] == "${{ needs.scan.outputs.branch }}"
    assert "extraheader" in step["run"] and "trap" in step["run"]
    assert "pull_request_target" not in text


def test_verify_tests_the_finished_bot_branch_read_only():
    # The bot's pull request never gets a CI run, so the arb and Kronos commits used to reach main untested.
    _, doc = load("daily-scan.yml")
    verify = doc["jobs"]["verify"]
    assert set(verify["needs"]) == {"scan", "arb", "kronos-commit"}  # after every commit that will land
    assert verify["permissions"] == {"contents": "read"}
    assert "continue-on-error" not in verify and not any("continue-on-error" in s for s in verify["steps"])
    assert not any("secrets." in str(s) or "github.token" in str(s) for s in verify["steps"])
    co = checkout(verify)
    assert co["with"] == {"ref": "${{ needs.scan.outputs.branch }}", "persist-credentials": False, "fetch-depth": 0}
    assert verify["outputs"] == {"sha": "${{ steps.head.outputs.sha }}"}
    head = verify["steps"][verify["steps"].index(co) + 1]  # before anything from the branch runs
    assert head["id"] == "head" and "git rev-parse HEAD" in head["run"]
    ci = "\n".join(s.get("run", "") for s in load("ci.yml")[1]["jobs"]["test"]["steps"])
    mine = "\n".join(s.get("run", "") for s in verify["steps"])
    for cmd in ("scripts/check_call_log.py --base", "scripts/check_trial_log.py --base", "python -m pytest -q",
                "pip install -r requirements.txt -r requirements-dev.txt pytest"):
        assert cmd in ci and cmd in mine, cmd
    assert "--strict" in mine
    # against the point the branch left main: a pull request merged during the scan must not fail the night
    assert "git merge-base origin/main HEAD" in mine


def job_runs(job, results, branch):
    """GitHub's rule for a job's `if`, for the few forms used here. Without always() every needed job must succeed."""
    cond = str(job.get("if", "success()"))
    if "always()" not in cond and any(results[n] != "success" for n in job["needs"]):
        return False
    cond = cond.replace("always()", "True").replace("success()", "True").replace("&&", "and")
    cond = cond.replace("needs.scan.outputs.branch", repr(branch))
    for name, result in results.items():
        cond = cond.replace(f"needs.{name}.result", repr(result))
    return eval(cond, {"__builtins__": {}})


@pytest.mark.parametrize("arb, forecast, kronos", [
    ("success", "success", "success"), ("failure", "success", "success"), ("cancelled", "success", "success"),
    ("skipped", "skipped", "skipped"), ("success", "failure", "skipped"), ("success", "success", "failure"),
    ("failure", "failure", "skipped"),
])
def test_an_arb_or_kronos_problem_never_stops_the_night_but_a_red_check_always_does(arb, forecast, kronos):
    jobs = load("daily-scan.yml")[1]["jobs"]
    done = {"scan": "success", "arb": arb, "kronos-forecast": forecast, "kronos-commit": kronos}
    assert job_runs(jobs["verify"], done, "bot/daily-scan-2026-12-30")
    for verdict in ("success", "failure", "cancelled", "skipped"):
        assert job_runs(jobs["land"], {**done, "verify": verdict}, "bot/daily-scan-2026-12-30") is (verdict == "success")


@pytest.mark.parametrize("scan", ["success", "skipped", "failure"])
def test_a_night_with_nothing_to_commit_tests_and_merges_nothing(scan):
    jobs = load("daily-scan.yml")[1]["jobs"]
    done = {"scan": scan, "arb": "skipped", "kronos-forecast": "skipped", "kronos-commit": "skipped"}
    assert not job_runs(jobs["verify"], done, "")
    assert not job_runs(jobs["land"], {**done, "verify": "skipped"}, "")


def test_watchdog_runs_the_tests_before_its_merge_but_after_asking_for_the_catch_up_scan():
    job = load("scan-watchdog.yml")[1]["jobs"]["watch"]
    steps = job["steps"]
    (catch_up,) = steps_with(job, "gh workflow run daily-scan.yml")
    (install,) = steps_with(job, "pip install")
    (tests,) = steps_with(job, "python -m pytest -q")
    (merge,) = steps_with(job, "ci_open_pr.sh")
    assert steps.index(catch_up) < steps.index(install) < steps.index(tests) < steps.index(merge)
    assert not any(k in s for s in (install, tests, merge) for k in ("if", "continue-on-error"))
    assert job["timeout-minutes"] >= 15  # the tests take 3 to 5 minutes
    (missed,) = steps_with(job, "Nightly scan missed")
    assert missed["if"] == "always() && steps.check.outcome == 'failure'"  # a red test must not hide a missed scan
    # the installed packages and the tests never see the write token: only the commit step sets it, as the scan does
    assert checkout(job)["with"]["persist-credentials"] is False
    assert merge["run"].index("extraheader") < merge["run"].index("ci_open_pr.sh")
    assert "trap" in merge["run"] and "--unset-all" in merge["run"]


def test_a_catch_up_scan_dispatches_the_pages_deploy_after_the_merge():
    # A scan the watchdog dispatched with GITHUB_TOKEN raises no workflow_run event, so pages.yml never heard of
    # it and the site stayed a day behind (2026-12-21 and 2026-12-23). The land job has to ask for the deploy.
    _, doc = load("daily-scan.yml")
    steps = doc["jobs"]["land"]["steps"]
    (deploy,) = steps_with(doc["jobs"]["land"], "gh workflow run pages.yml")
    (merge,) = steps_with(doc["jobs"]["land"], "ci_open_pr.sh")
    assert steps.index(deploy) > steps.index(merge)
    assert "--ref main" in deploy["run"] and env_of(deploy)["GH_TOKEN"] == "${{ github.token }}"
    # scheduled and hand-started runs already deploy through workflow_run: do not pay for a second one
    assert deploy["if"] == "github.triggering_actor == 'github-actions[bot]'"
    _, pages = load("pages.yml")
    assert "workflow_dispatch" in pages[True]  # YAML reads the key `on` as True


def test_kronos_commit_runs_only_after_a_good_forecast():
    _, doc = load("daily-scan.yml")
    cond = doc["jobs"]["kronos-commit"]["if"]
    assert "always()" in cond and "needs.scan.outputs.branch != ''" in cond
    assert "needs.kronos-forecast.result == 'success'" in cond
    assert doc["jobs"]["kronos-commit"]["needs"] == ["scan", "arb", "kronos-forecast"]


def test_scan_and_arb_push_with_a_scoped_token_header():
    _, doc = load("daily-scan.yml")
    for j in ("scan", "arb"):
        job = doc["jobs"][j]
        assert checkout(job)["with"]["persist-credentials"] is False, j
        (step,) = steps_with(job, "ci_open_pr.sh")
        assert "http.https://github.com/.extraheader" in step["run"], j
        assert "trap" in step["run"] and "--unset-all" in step["run"], j
        assert step["run"].index("extraheader") < step["run"].index("ci_open_pr.sh"), j


def test_concurrency_groups():
    _, doc = load("daily-scan.yml")
    assert doc["jobs"]["scan"]["concurrency"]["group"] == "repo-push"
    for j in ("arb", "kronos-commit"):
        c = doc["jobs"][j]["concurrency"]
        assert c["group"] == "scan-branch-${{ github.run_id }}" and c["cancel-in-progress"] is False


def test_watchdog_and_sec_merge_in_their_single_commit_step():
    for name, job in (("scan-watchdog.yml", "watch"), ("sec-refresh.yml", "refresh")):
        _, doc = load(name)
        (step,) = steps_with(doc["jobs"][job], "ci_open_pr.sh")
        assert "MERGE=1" in step["run"] or env_of(step).get("MERGE") == "1", name
        assert "FORCE=1" in step["run"], name


def test_no_expression_in_run_blocks_and_no_privileged_triggers():
    for name in ("daily-scan.yml", "scan-watchdog.yml", "sec-refresh.yml"):
        text, doc = load(name)
        assert "pull_request_target" not in text and "workflow_run" not in text
        for job in doc["jobs"].values():
            for s in job.get("steps", []):
                assert "${{" not in s.get("run", ""), (name, s.get("name"))
