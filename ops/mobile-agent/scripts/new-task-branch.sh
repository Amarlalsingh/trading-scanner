#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/common.sh"

PROJECT="${1:?usage: new-task-branch.sh <project> <task-name>}"
TASK_NAME="${2:?usage: new-task-branch.sh <project> <task-name>}"

load_project "$PROJECT"
ensure_repo_exists
require_clean_worktree

SLUG="$(printf '%s' "$TASK_NAME" | tr '[:upper:]' '[:lower:]' | sed 's/[^a-z0-9]\+/-/g; s/^-//; s/-$//')"
STAMP="$(date -u +%Y%m%d-%H%M)"
BRANCH="agent/${STAMP}-${SLUG}"

git -C "$REPO_DIR" fetch "$DEFAULT_REMOTE" "$DEFAULT_BASE_BRANCH"
git -C "$REPO_DIR" checkout "$DEFAULT_BASE_BRANCH"
git -C "$REPO_DIR" pull --ff-only "$DEFAULT_REMOTE" "$DEFAULT_BASE_BRANCH"
git -C "$REPO_DIR" checkout -b "$BRANCH"

echo "$BRANCH"
