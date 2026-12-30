#!/usr/bin/env bash
# Push HEAD to a bot branch, open (or update) a pull request into main, and optionally squash-merge it.
# Inputs (environment): BRANCH (must match ^bot/[a-z0-9._/-]+$), TITLE, BODY, optional FORCE=1, GH_TOKEN for gh.
#   MERGE=1       after the push and PR, squash-merge the PR, delete its branch, and pin the merge to HEAD
#                 (--match-head-commit), so a branch that moved is refused. A failed merge exits non-zero.
#   MERGE_ONLY=1  skip the push and PR: only merge the open PR of BRANCH at the checked-out HEAD (TITLE not needed).
# Never pulls or rebases. A rerun with FORCE=1 replaces the branch; without it the push must be a fast-forward.
set -euo pipefail

BRANCH="${BRANCH:-}"
TITLE="${TITLE:-}"
BODY="${BODY:-}"

if ! [[ "$BRANCH" =~ ^bot/[a-z0-9._/-]+$ ]]; then
  echo "::error::refusing branch name (must match ^bot/[a-z0-9._/-]+\$)"
  exit 1
fi

# merge_pr <number>: squash-merge, delete the branch, only if the PR head is still the commit checked out here.
merge_pr() {
  local num="$1" sha repo_args=()
  sha="$(git rev-parse HEAD)"
  # repo_args may be empty: the ${arr[@]+...} form keeps bash 3.2 (macOS) from failing under set -u.
  # With -R gh does not touch local branches (the runner checkout is not needed after the merge).
  if [ -n "${GITHUB_REPOSITORY:-}" ]; then repo_args=(-R "$GITHUB_REPOSITORY"); fi
  if ! gh pr merge "$num" ${repo_args[@]+"${repo_args[@]}"} --squash --delete-branch --match-head-commit "$sha"; then
    echo "::error::could not merge PR #$num for $BRANCH at $sha. Check the PR for conflicts, a moved branch or a branch rule"
    exit 1
  fi
}

# --head matches the branch name only, so a fork's pull request can carry it too: take only our own repository's.
find_pr() {
  gh pr list --head "$BRANCH" --base main --state open --limit 100 --json number,isCrossRepository \
    --jq 'map(select(.isCrossRepository == false))[0].number // empty'
}

if [ "${MERGE_ONLY:-}" = "1" ]; then
  num="$(find_pr)"
  if [ -z "$num" ]; then
    echo "::error::no open pull request for $BRANCH to merge"
    exit 1
  fi
  merge_pr "$num"
  exit 0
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

existing="$(find_pr)"
if [ -z "$existing" ]; then
  if ! gh pr create --base main --head "$BRANCH" --title "$TITLE" --body "$BODY"; then
    echo "::error::could not open the pull request. Check Settings > Actions > General > Allow GitHub Actions to create and approve pull requests"
    exit 1
  fi
  num="$(find_pr)"
else
  gh pr edit "$existing" --title "$TITLE" --body "$BODY"
  num="$existing"
fi

if [ "${MERGE:-}" = "1" ]; then
  if [ -z "$num" ]; then
    echo "::error::could not find the pull request number for $BRANCH, so it was not merged"
    exit 1
  fi
  merge_pr "$num"
fi
