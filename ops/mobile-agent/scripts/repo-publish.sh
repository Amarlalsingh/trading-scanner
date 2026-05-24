#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/common.sh"

PROJECT="${1:?usage: repo-publish.sh <project> <commit-message> [--draft] [--no-pr]}"
COMMIT_MESSAGE="${2:?usage: repo-publish.sh <project> <commit-message> [--draft] [--no-pr]}"
shift 2

DRAFT_PR=0
OPEN_PR=1
for arg in "$@"; do
  case "$arg" in
    --draft) DRAFT_PR=1 ;;
    --no-pr) OPEN_PR=0 ;;
    *)
      echo "Unknown option: $arg"
      exit 1
      ;;
  esac
done

load_project "$PROJECT"
ensure_repo_exists

BRANCH="$(git -C "$REPO_DIR" rev-parse --abbrev-ref HEAD)"
if [[ "$BRANCH" == "$DEFAULT_BASE_BRANCH" ]]; then
  echo "Refusing to publish from base branch: $BRANCH"
  exit 1
fi

run_validation_commands

git -C "$REPO_DIR" add -A
if ! git -C "$REPO_DIR" diff --cached --quiet; then
  git -C "$REPO_DIR" commit -m "$COMMIT_MESSAGE"
else
  echo "No local changes to commit"
fi

git -C "$REPO_DIR" push -u "$DEFAULT_REMOTE" "$BRANCH"

if [[ "$OPEN_PR" -eq 0 ]]; then
  exit 0
fi

if ! command -v gh >/dev/null 2>&1; then
  echo "gh is not installed; skipping PR creation"
  exit 0
fi

if gh pr view "$BRANCH" >/dev/null 2>&1; then
  echo "PR already exists for $BRANCH"
  exit 0
fi

BODY_FILE="$(mktemp)"
{
  echo "Automated mobile-agent publish for \`$PROJECT\`."
  echo
  echo "Validation completed before push:"
  while IFS= read -r cmd; do
    [[ -n "$cmd" ]] || continue
    echo "- \`$cmd\`"
  done < <(print_validation_commands)
} >"$BODY_FILE"

PR_ARGS=(pr create --base "$DEFAULT_PR_BASE" --head "$BRANCH" --title "$COMMIT_MESSAGE" --body-file "$BODY_FILE")
if [[ "$DRAFT_PR" -eq 1 ]]; then
  PR_ARGS+=(--draft)
fi

gh "${PR_ARGS[@]}"
rm -f "$BODY_FILE"
