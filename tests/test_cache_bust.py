"""A file served with the immutable Cache-Control header must get a new ?v= whenever its content changes (compared with origin/main)."""
import json
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
REF = "origin/main"


def git(*args):
    return subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)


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


@pytest.mark.skipif(git("rev-parse", "--verify", REF).returncode != 0, reason="no origin/main to compare with")
def test_changed_immutable_assets_have_a_new_version():
    def now(n):
        return (SITE / n).read_text()

    def then(n):
        r = git("show", f"{REF}:site/{n}")
        return r.stdout if r.returncode == 0 else ""

    stale = []
    for name in (n.replace("\\", "") for n in immutable_files()):
        if git("diff", "--quiet", REF, "--", f"site/{name}").returncode == 0:
            continue  # unchanged, same version is fine
        if not versions(now, name) or versions(now, name) <= versions(then, name):
            stale.append(name)
    assert not stale, f"changed since {REF} but ?v= not bumped: {stale}"
