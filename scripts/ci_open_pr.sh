#!/usr/bin/env bash
# Push HEAD to a bot branch and open (or update) a pull request into main.
# Inputs (environment): BRANCH (must match ^bot/[a-z0-9._/-]+$), TITLE, BODY, optional FORCE=1, GH_TOKEN for gh.
# Never pulls or rebases. A rerun with FORCE=1 replaces the branch; without it the push must be a fast-forward.
set -euo pipefail

BRANCH="${BRANCH:-}"
TITLE="${TITLE:-}"
BODY="${BODY:-}"

if ! [[ "$BRANCH" =~ ^bot/[a-z0-9._/-]+$ ]]; then
  echo "::error::refusing branch name (must match ^bot/[a-z0-9._/-]+\$)"
  exit 1
fi
if [ -z "$TITLE" ]; then
  echo "::error::TITLE is empty"
  exit 1
fi

push_args=(origin "HEAD:refs/heads/$BRANCH")
if [ "${FORCE:-}" = "1" ]; then
  push_args=(--force "${push_args[@]}")
fi

pushed=0
for attempt in 1 2 3; do
  if git push "${push_args[@]}"; then
    pushed=1
    break
  fi
  echo "push attempt $attempt failed, retrying"
  sleep $((attempt * ${PUSH_RETRY_SLEEP:-5}))
done
if [ "$pushed" != "1" ]; then
  echo "::error::push to $BRANCH failed after 3 attempts"
  exit 1
fi

existing="$(gh pr list --head "$BRANCH" --base main --state open --json number --jq '.[0].number // empty')"
if [ -z "$existing" ]; then
  if ! gh pr create --base main --head "$BRANCH" --title "$TITLE" --body "$BODY"; then
    echo "::error::could not open the pull request. Check Settings > Actions > General > Allow GitHub Actions to create and approve pull requests"
    exit 1
  fi
else
  gh pr edit "$existing" --title "$TITLE" --body "$BODY"
fi
