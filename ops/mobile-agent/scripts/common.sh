#!/usr/bin/env bash
set -euo pipefail

OPS_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SHARED_ENV_FILE="${MOBILE_AGENT_ENV_FILE:-$OPS_DIR/.env}"

load_shared_env() {
  if [[ -f "$SHARED_ENV_FILE" ]]; then
    # shellcheck disable=SC1090
    source "$SHARED_ENV_FILE"
  fi
}

load_project() {
  local project="${1:?project name required}"
  load_shared_env

  PROJECT_FILE="$OPS_DIR/projects/${project}.env"
  if [[ ! -f "$PROJECT_FILE" ]]; then
    echo "Unknown project: $project"
    exit 1
  fi

  # shellcheck disable=SC1090
  source "$PROJECT_FILE"

  : "${REPO_DIR:?REPO_DIR is required}"
  : "${REPO_GIT_URL:?REPO_GIT_URL is required}"

  DEFAULT_REMOTE="${DEFAULT_REMOTE:-origin}"
  DEFAULT_BASE_BRANCH="${DEFAULT_BASE_BRANCH:-main}"
  DEFAULT_PR_BASE="${DEFAULT_PR_BASE:-$DEFAULT_BASE_BRANCH}"
  DEFAULT_OPENCODE_MODEL="${DEFAULT_OPENCODE_MODEL:-${OPENCODE_MODEL:-}}"
}

ensure_repo_exists() {
  if [[ ! -d "$REPO_DIR/.git" ]]; then
    echo "Repo not found at $REPO_DIR"
    exit 1
  fi
}

print_validation_commands() {
  local i=1 key
  while true; do
    key="VALIDATE_CMD_${i}"
    if [[ -z "${!key:-}" ]]; then
      break
    fi
    printf '%s\n' "${!key}"
    i=$((i + 1))
  done
}

run_validation_commands() {
  local cmd count=0
  while IFS= read -r cmd; do
    [[ -n "$cmd" ]] || continue
    count=$((count + 1))
    echo "==> $cmd"
    (
      cd "$REPO_DIR"
      bash -lc "$cmd"
    )
  done < <(print_validation_commands)

  if [[ "$count" -eq 0 ]]; then
    echo "No validation commands configured for $PROJECT_NAME"
    exit 1
  fi
}

require_clean_worktree() {
  local status
  status="$(git -C "$REPO_DIR" status --porcelain)"
  if [[ -n "$status" ]]; then
    echo "Working tree is not clean:"
    echo "$status"
    exit 1
  fi
}
