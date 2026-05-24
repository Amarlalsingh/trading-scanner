#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/common.sh"

PROJECT="${1:?usage: repo-status.sh <project>}"

load_project "$PROJECT"
ensure_repo_exists

echo "project: $PROJECT_NAME"
echo "repo: $REPO_DIR"
echo "remote: $(git -C "$REPO_DIR" remote get-url "$DEFAULT_REMOTE")"
echo "branch: $(git -C "$REPO_DIR" rev-parse --abbrev-ref HEAD)"
echo "last_commit: $(git -C "$REPO_DIR" log -1 --pretty=format:'%h %s')"
echo "status:"
git -C "$REPO_DIR" status --short
