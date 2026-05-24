#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck disable=SC1091
source "$SCRIPT_DIR/common.sh"

PROJECT="${1:?usage: repo-validate.sh <project>}"

load_project "$PROJECT"
ensure_repo_exists
run_validation_commands
