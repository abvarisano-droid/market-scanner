"""The kronos-commit job runs a copy of a few files made by the workflow's "Copy the trusted scripts" step.
Rebuild that folder from the workflow text and check kronos_bands.py imports from it (no network, no data)."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
STEP = "Copy the trusted scripts (before the artifact is read)"


def workflow_cp_lines() -> tuple[list[tuple[str, str]], bool]:
    lines = (REPO / ".github" / "workflows" / "daily-scan.yml").read_text(encoding="utf-8").splitlines()
    start = next(i for i, ln in enumerate(lines) if STEP in ln)
    cps, init = [], False
    for ln in lines[start + 1:]:
        s = ln.strip()
        if s.startswith("- ") and "name:" in s or s.startswith("- uses:"):
            break  # next step
        m = re.match(r'cp (\S+) "\$T/(\w+)/"$', s)
        if m:
            cps.append((m.group(1), m.group(2)))
        if s == ': > "$T/scanner/__init__.py"':
            init = True
    return cps, init


def build(tmp: Path, cps, init=True) -> Path:
    (tmp / "scripts").mkdir(parents=True)
    (tmp / "scanner").mkdir()
    for src, sub in cps:
        shutil.copy(REPO / src, tmp / sub)
    if init:
        (tmp / "scanner" / "__init__.py").write_text("")
    return tmp


def run_help(tmp: Path):
    return subprocess.run([sys.executable, "-I", "-B", str(tmp / "scripts" / "kronos_bands.py"), "--help"],
                          cwd=tmp, capture_output=True, text=True, timeout=60)


def test_workflow_step_parses():
    cps, init = workflow_cp_lines()
    assert ("scripts/kronos_bands.py", "scripts") in cps and ("scanner/tickerfile.py", "scanner") in cps and init


def test_trusted_copy_imports(tmp_path):
    cps, init = workflow_cp_lines()
    r = run_help(build(tmp_path, cps, init))
    assert r.returncode == 0, r.stderr
    assert "ModuleNotFoundError" not in r.stderr


def test_trusted_copy_without_tickerfile_fails(tmp_path):
    cps, init = workflow_cp_lines()
    cps = [c for c in cps if c[0] != "scanner/tickerfile.py"]
    r = run_help(build(tmp_path, cps, init))
    assert r.returncode != 0 and "ModuleNotFoundError" in r.stderr
