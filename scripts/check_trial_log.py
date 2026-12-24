"""CI check for the backtester's trial log. Exit 1 if a row that is already on the base branch was changed or removed.

    python scripts/check_trial_log.py --base origin/main

The log's own seal cannot see a file that was edited and then sealed again. Only the copy on main can.
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scanner import calllog  # noqa: E402
from scanner.backtest import config, trials  # noqa: E402


def problems(root: Path, base: str) -> list[str]:
    git = lambda *args: subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, encoding="utf-8")  # noqa: E731
    if git("rev-parse", "--verify", "--quiet", f"{base}^{{commit}}").returncode:
        return [f"cannot find {base} to compare with"]
    shown = git("show", f"{base}:{config.LOG_PATH}")
    before = shown.stdout if shown.returncode == 0 else ""  # the base has no log yet
    path = Path(root) / config.LOG_PATH
    now = path.read_text(encoding="utf-8") if path.exists() else ""
    try:
        trials.read(path)
    except trials.TrialLogError as exc:
        return [str(exc)]
    return calllog.compare_to_base(before, now, trials.COLS, strict=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--base", required=True, help="git ref holding the published log, e.g. origin/main")
    a = ap.parse_args(argv)
    found = problems(ROOT, a.base)
    print("\n - ".join(["TRIAL LOG CHECK FAILED", *found]) if found else f"trial log ok, compared with {a.base}")
    return 1 if found else 0


if __name__ == "__main__":
    raise SystemExit(main())
