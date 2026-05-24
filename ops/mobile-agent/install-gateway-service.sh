#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ENV_FILE="${MOBILE_AGENT_ENV_FILE:-$ROOT_DIR/.env}"

if [[ -f "$ENV_FILE" ]]; then
  # shellcheck disable=SC1090
  source "$ENV_FILE"
fi

HERMES_PROFILE="${HERMES_PROFILE:-coder}"

if ! command -v hermes >/dev/null 2>&1; then
  echo "hermes is not installed"
  exit 1
fi

echo "==> Installing Hermes gateway as a system service for profile: $HERMES_PROFILE"
sudo hermes -p "$HERMES_PROFILE" gateway install --system
sudo hermes -p "$HERMES_PROFILE" gateway start --system
sudo hermes -p "$HERMES_PROFILE" gateway status --system

cat <<EOF

Gateway installed. Useful follow-up commands:
  sudo hermes -p $HERMES_PROFILE gateway stop --system
  sudo hermes -p $HERMES_PROFILE gateway start --system
  sudo hermes -p $HERMES_PROFILE gateway status --system
  journalctl -u hermes-gateway -f
EOF
