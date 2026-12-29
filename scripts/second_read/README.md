Scripts behind docs/second-read-2026-12-29.md. Standard library only (no pandas). Run from the repo root:
`python3 -I scripts/second_read/recompute.py "$PWD"` (likewise cluster.py, gap.py, delist_effect.py, ungraded.py).

`stand_in/` is a minimal pytest stand-in used because pytest and pandas are not installed on the review
machine. It is not a replacement for `python -m pytest`:
`PYTHONPATH=scripts/second_read/stand_in/pytest_shim:scripts/second_read/stand_in/pandas_stub python3 scripts/second_read/stand_in/run_tests.py "$PWD" $(cat scripts/second_read/stand_in/modules.txt)`
