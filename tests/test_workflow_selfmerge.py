"""Bot PRs merge themselves: structure checks on the three bot workflows (parsed YAML, no network)."""
from pathlib import Path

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
    assert set(land["needs"]) == {"scan", "arb", "kronos-forecast", "kronos-commit"}
    cond = land["if"]
    assert "always()" in cond and "needs.scan.outputs.branch != ''" in cond
    assert land["permissions"] == {"contents": "write", "pull-requests": "write", "actions": "write"}
    assert land["concurrency"]["group"] == "scan-branch-${{ github.run_id }}"
    assert land["concurrency"]["cancel-in-progress"] is False
    co = checkout(land)
    assert co["with"]["ref"] == "${{ needs.scan.outputs.branch }}" and co["with"]["persist-credentials"] is False
    (step,) = steps_with(land, "ci_open_pr.sh")
    assert "MERGE_ONLY=1" in step["run"] and env_of(step)["BRANCH"] == "${{ needs.scan.outputs.branch }}"
    assert "extraheader" in step["run"] and "trap" in step["run"]
    assert "pull_request_target" not in text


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


def test_gate_and_scan_checkout_current_main_even_on_manual_dispatch():
    _, doc = load("daily-scan.yml")
    assert doc[True]["workflow_dispatch"]["inputs"]["force"]["default"] is True
    gate = doc["jobs"]["gate"]
    assert 'if [ "$EVENT" = "workflow_dispatch" ] && [ "$FORCE" = "true" ]' in steps_with(gate, "--need-scan")[0]["run"]
    assert [checkout(doc["jobs"][j])["with"].get("ref") for j in ("gate", "scan")] == ["main", "main"]


def test_no_night_makes_a_new_ai_price_range():
    """Taken off the site on December 31, 2026: the forecast job is off, its commit job needs its success, and the
    scan still lands."""
    doc = load("daily-scan.yml")[1]
    assert doc["jobs"]["kronos-forecast"]["if"] is False
    assert "needs.kronos-forecast.result == 'success'" in doc["jobs"]["kronos-commit"]["if"]
    assert doc["jobs"]["land"]["if"].startswith("always()")
