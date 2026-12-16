#!/usr/bin/env bash
# One-command check: scrubbed env, no network, sample export in a temp copy, full pytest, call-log check,
# and a guard that the real tree is not changed by the run.
# Python: $VERIFY_PYTHON, else python3 on PATH (it needs the requirements installed).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PY="${VERIFY_PYTHON:-python3}"
PY="$(command -v "$PY")" || { echo "verify: python not found (set VERIFY_PYTHON)"; exit 1; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/home"
# node-based tests skip without node, so keep its folder on the scrubbed PATH when it exists.
NODE_DIR=""
if NODE_BIN="$(command -v node)"; then NODE_DIR=":$(dirname "$NODE_BIN")"; fi

before="$(git -C "$ROOT" status --porcelain)"

# Minimal environment: no secrets (MARKET_TEAM_ANTHROPIC_API_KEY etc.), no network, no bytecode or cache writes.
run() {
  env -i PATH="/usr/bin:/bin:$(dirname "$PY")$NODE_DIR" HOME="$TMP/home" LANG=C.UTF-8 \
    PYTHONDONTWRITEBYTECODE=1 VERIFY_BLOCK_NETWORK=1 "$@"
}

echo "== sample export in a temp copy"
mkdir -p "$TMP/copy"
rsync -a --exclude .git --exclude .pytest_cache --exclude __pycache__ "$ROOT/" "$TMP/copy/"
(cd "$TMP/copy" && run "$PY" scripts/export_site.py --sample >/dev/null)

echo "== pytest"
(cd "$ROOT" && run "$PY" -m pytest -q -p no:cacheprovider)

echo "== call log"
(cd "$ROOT" && run "$PY" scripts/check_call_log.py)

echo "== tree unchanged"
after="$(git -C "$ROOT" status --porcelain)"
if [ "$before" != "$after" ]; then
  echo "verify: the run changed the working tree:"
  diff <(printf '%s\n' "$before") <(printf '%s\n' "$after") || true
  exit 1
fi
echo "verify: OK"
