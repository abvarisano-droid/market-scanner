"""A file served with the immutable Cache-Control header must get a new ?v= whenever its content changes (compared with main)."""
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
REF = "origin/main"


def git(*args, repo=ROOT):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)


def published(repo=ROOT):
    """The commit that is live: origin/main, or the newest main commit this branch holds when origin/main is older.

    origin/main alone let a real miss through: in a clone of a clone it stood 32 commits back, so every file
    looked bumped. Main is only ever squash merged, so its commits end in their number, "(#118)"."""
    if git("rev-parse", "--verify", REF, repo=repo).returncode:
        pytest.fail(f"no {REF} to compare with: run git fetch origin main")
    for line in git("log", "--first-parent", "--format=%H %s", repo=repo).stdout.splitlines():
        sha, subject = line.split(" ", 1)
        if re.search(r"\(#\d+\)$", subject):
            held = git("merge-base", "--is-ancestor", sha, REF, repo=repo).returncode == 0
            return REF if held else sha
    return REF


def immutable_files():
    for rule in json.loads((ROOT / "vercel.json").read_text())["headers"]:
        if any("immutable" in h["value"] for h in rule["headers"]) and "has" in rule:
            return re.findall(r"[\w-]+\\\.\w+", rule["source"].replace("\\\\", "\\"))
    raise AssertionError("no immutable rule in vercel.json")


def versions(read, name):
    pat = re.compile(re.escape(name) + r"\?v=([\w.-]+)")
    out = set()
    for page in [*SITE.glob("*.html"), *SITE.glob("*.js")]:
        text = read(page.name)
        if text:
            out.update(pat.findall(text))
    return out


def test_immutable_list_is_the_vercel_rule():
    names = [n.replace("\\", "") for n in immutable_files()]
    assert {"app.js", "v5.js", "terminal.js", "style.css"} <= set(names)


def test_an_old_origin_main_is_not_taken_for_the_live_site(tmp_path):
    def commit(subject):
        done = git("-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                   "commit", "-q", "--allow-empty", "-m", subject, repo=tmp_path)
        assert done.returncode == 0, done.stderr
        return git("rev-parse", "HEAD", repo=tmp_path).stdout.strip()
    git("init", "-q", repo=tmp_path)
    old = commit("Redesign (#84)")
    with pytest.raises(pytest.fail.Exception, match="no origin/main"):
        published(tmp_path)
    git("update-ref", f"refs/remotes/{REF}", old, repo=tmp_path)
    live = commit("Daily scan (#118)")
    commit("Work on a branch")
    assert published(tmp_path) == live
    git("update-ref", f"refs/remotes/{REF}", live, repo=tmp_path)
    assert published(tmp_path) == REF


def test_changed_immutable_assets_have_a_new_version():
    ref = published()

    def now(n):
        return (SITE / n).read_text()

    def then(n):
        r = git("show", f"{ref}:site/{n}")
        return r.stdout if r.returncode == 0 else ""

    stale = []
    for name in (n.replace("\\", "") for n in immutable_files()):
        if git("diff", "--quiet", ref, "--", f"site/{name}").returncode == 0:
            continue  # unchanged, same version is fine
        # every page that loads the file needs the new mark, so no published one may be left
        if not versions(now, name) or versions(now, name) & versions(then, name):
            stale.append(name)
    assert not stale, f"changed since {ref} but ?v= not bumped: {stale}"
