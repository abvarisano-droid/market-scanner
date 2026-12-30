"""When was each logged call published? The time of the first main commit whose data/picks.csv holds the row.

Main is only ever changed by squash merges (and, before pull requests, by direct commits), so a row became public
with the first first-parent commit that carried it; its committer time is the publishing time. That time replaces
the scan's own run time (source scan_run, a lower bound) in data/published.csv, which sits next to the call log and
is derived data: data/picks.csv is only read, never changed.

    python scripts/published_from_git.py [--ref HEAD]

Needs the full history, so it refuses a shallow clone; the nightly scan checks out with fetch-depth 0.
Local only, no network.
"""
from __future__ import annotations

import argparse
import csv
import io
import subprocess
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scanner import tracker  # noqa: E402

LOG = "data/picks.csv"


def git(*args: str, repo: Path = ROOT) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def first_seen(ref: str = "HEAD", repo: Path = ROOT) -> dict:
    """{pub_key: (commit time UTC, sha)} for every row of the log, from the oldest first-parent commit that holds it."""
    seen: dict = {}
    for line in git("log", "--first-parent", "--reverse", "--format=%H %cI", ref, "--", LOG, repo=repo).splitlines():
        sha, when = line.split(" ", 1)
        try:
            text = git("show", f"{sha}:{LOG}", repo=repo)
        except subprocess.CalledProcessError:  # the commit removed the file
            continue
        at = pd.Timestamp(when).tz_convert("UTC")
        for row in csv.DictReader(io.StringIO(text)):
            seen.setdefault(tracker.pub_key(row), (at, sha))
    return seen


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ref", default="HEAD")
    a = ap.parse_args(argv)
    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        print("shallow clone: its one commit would date every call, so nothing is written (fetch the full history)",
              file=sys.stderr)
        return 1
    seen = first_seen(a.ref)
    pub = tracker.load_published()
    led = tracker.load()
    keys = [tracker.pub_key(r) for r in led.to_dict("records")]
    out, missing = dict(pub), 0
    for k in keys:
        if k in seen:
            out[k] = (seen[k][0], tracker.MAIN_COMMIT)
        elif k not in out:
            missing += 1
    tracker.save_published({k: out[k] for k in keys if k in out})
    print(f"{sum(k in seen for k in keys)} of {len(keys)} calls dated from main commits, "
          f"{sum(out.get(k, (None, ''))[1] == tracker.SCAN_RUN for k in keys)} still from the scan run, {missing} unknown")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
