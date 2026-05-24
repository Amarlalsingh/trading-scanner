#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/common.sh"

PROJECT="${1:?usage: opencode-task.sh <project> <prompt...>}"
shift

if [[ "$#" -eq 0 ]]; then
  echo "Prompt is required"
  exit 1
fi

load_project "$PROJECT"
ensure_repo_exists

if ! command -v opencode >/dev/null 2>&1; then
  echo "opencode is not installed"
  exit 1
fi

MODEL="${OPENCODE_MODEL:-$DEFAULT_OPENCODE_MODEL}"
ARGS=(run --dir "$REPO_DIR")

if [[ -n "$MODEL" ]]; then
  ARGS+=(--model "$MODEL")
fi

if [[ -n "${OPENCODE_SERVER_URL:-}" ]]; then
  ARGS+=(--attach "$OPENCODE_SERVER_URL")
fi

opencode "${ARGS[@]}" "$*"
