#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${MOBILE_AGENT_ENV_FILE:-$ROOT_DIR/.env}"

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi

SUDO=""
if [[ "${EUID}" -ne 0 ]]; then
  SUDO="sudo"
fi

REPO_CHECKOUT_ROOT="${REPO_CHECKOUT_ROOT:-/srv/repos}"
TARGET_REPO_URL="${TARGET_REPO_URL:-https://github.com/Amarlalsingh/trading-scanner.git}"
TARGET_REPO_DIR="${TARGET_REPO_DIR:-$REPO_CHECKOUT_ROOT/trading-scanner}"

echo "==> Installing base packages"
if command -v apt-get >/dev/null 2>&1; then
  $SUDO apt-get update
  $SUDO apt-get install -y \
    ca-certificates \
    curl \
    git \
    gh \
    jq \
    python3 \
    python3-pip \
    python3-venv \
    ripgrep \
    tmux \
    build-essential \
    nodejs \
    npm
else
  echo "Unsupported package manager. Install git, gh, python3, nodejs, npm, jq, and tmux manually."
  exit 1
fi

if ! command -v hermes >/dev/null 2>&1; then
  echo "==> Installing Hermes"
  curl -fsSL https://raw.githubusercontent.com/NousResearch/hermes-agent/main/scripts/install.sh | bash
fi

if ! command -v opencode >/dev/null 2>&1; then
  echo "==> Installing OpenCode"
  curl -fsSL https://opencode.ai/install | bash
fi

echo "==> Ensuring checkout root exists"
$SUDO mkdir -p "$REPO_CHECKOUT_ROOT"
$SUDO chown "$(id -u)":"$(id -g)" "$REPO_CHECKOUT_ROOT"

if [[ ! -d "$TARGET_REPO_DIR/.git" ]]; then
  echo "==> Cloning repository to $TARGET_REPO_DIR"
  git clone "$TARGET_REPO_URL" "$TARGET_REPO_DIR"
else
  echo "==> Repository already exists at $TARGET_REPO_DIR"
fi

echo "==> Next steps"
cat <<EOF
1. Edit $ENV_FILE with Telegram and GitHub credentials.
2. Run:
   hermes -p ${HERMES_PROFILE:-coder} model
   hermes -p ${HERMES_PROFILE:-coder} gateway setup
3. Authenticate GitHub CLI if GH_TOKEN is not set:
   gh auth login
4. Install the Hermes system service:
   bash $ROOT_DIR/install-gateway-service.sh
EOF
