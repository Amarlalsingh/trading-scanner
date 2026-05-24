# Mobile Agent Runner

This directory sets up an always-on coding runner for this repository:

- `Telegram` is the control surface
- `Hermes` is the long-running messaging agent
- `OpenCode` is the optional coding worker
- `GitHub` is the source of truth for branches and PRs

The target deployment is a Linux VPS. The laptop does not need to stay online.

## Architecture

```text
Telegram DM / topics
    ↓
Hermes gateway on VPS
    ↓
Repo-local tools and optional OpenCode runs
    ↓
Validation commands
    ↓
git push + gh pr create
    ↓
GitHub branch / PR
```

`AGENT.md` at the repo root remains the main project instruction file. Hermes will pick it up automatically when operating inside this repository.

## Layout

```text
ops/mobile-agent/
  .env.example                  Shared VPS/env template
  bootstrap-vps.sh              Installs Hermes, OpenCode, gh, and repo checkout
  install-gateway-service.sh    Installs Hermes as a system service on the VPS
  projects/
    trading-scanner.env         Repo-specific commands and defaults
  scripts/
    common.sh                   Shared loader/helpers
    new-task-branch.sh          Create a clean task branch from main
    opencode-task.sh            Run OpenCode against this repo
    repo-publish.sh             Validate, commit, push, and optionally open PR
    repo-status.sh              Quick branch/dirty-state summary
    repo-validate.sh            Run the repo validation pipeline
  templates/
    opencode.jsonc.example      Minimal OpenCode config template
```

## Quick Start

Run these on the VPS after cloning the repo.

1. Copy the shared env template.

```bash
cd /srv/repos/trading-scanner
cp ops/mobile-agent/.env.example ops/mobile-agent/.env
```

2. Edit `ops/mobile-agent/.env` with:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_ALLOWED_USERS`
- `GH_TOKEN` or complete `gh auth login`
- optional OpenCode credentials like `OPENCODE_GO_API_KEY` or `OPENCODE_ZEN_API_KEY`

3. Bootstrap the machine.

```bash
bash ops/mobile-agent/bootstrap-vps.sh
```

4. Configure Hermes once interactively.

```bash
hermes -p coder model
hermes -p coder gateway setup
```

For Telegram polling on an always-on VPS, no webhook URL is required.

5. Install Hermes as a boot-time system service.

```bash
bash ops/mobile-agent/install-gateway-service.sh
```

6. Verify repo state.

```bash
bash ops/mobile-agent/scripts/repo-status.sh trading-scanner
```

## Recommended Hermes Setup

Use a dedicated Hermes profile for coding work:

- profile: `coder`
- Telegram DM with topic mode enabled
- one topic per task stream when you want isolated context

Useful Telegram-side patterns:

- one topic for `Trading Scanner`
- one topic for `Review`
- one topic for `Ops`

Hermes supports Telegram topic isolation natively, so each topic can hold a separate session.

## Repo Workflow

Start a clean task branch:

```bash
bash ops/mobile-agent/scripts/new-task-branch.sh trading-scanner "fix mobile agent flow"
```

Run validation:

```bash
bash ops/mobile-agent/scripts/repo-validate.sh trading-scanner
```

Run OpenCode non-interactively inside this repo:

```bash
bash ops/mobile-agent/scripts/opencode-task.sh trading-scanner "Review the current branch for regressions"
```

Publish changes after validation:

```bash
bash ops/mobile-agent/scripts/repo-publish.sh trading-scanner "add mobile agent runner scaffold" --draft
```

`repo-publish.sh` will:

- run configured validation commands
- create a git commit if there are local changes
- push the current branch
- create a PR with `gh` if one does not already exist

## Environment Notes

Hermes Telegram env vars are the important ones for the gateway:

- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_ALLOWED_USERS`
- optional `TELEGRAM_HOME_CHANNEL`
- optional `TELEGRAM_WEBHOOK_URL` and `TELEGRAM_WEBHOOK_SECRET`

OpenCode options:

- `OPENCODE_GO_API_KEY` for OpenCode Go
- `OPENCODE_ZEN_API_KEY` for OpenCode Zen
- or use `opencode auth login` for other providers

## Validation Policy

This repo is configured to validate with:

1. `npm run lint`
2. `npm run build`
3. `python3 -m compileall backend-python/app backend-python/scripts`

If your VPS uses a different install layout, update `projects/trading-scanner.env`.

This frontend build fetches Google Fonts during `next build`, so the VPS needs outbound access to `fonts.googleapis.com` unless the app is later switched to local fonts.

## Operational Guardrails

- Use a dedicated VPS clone of the repo for agent work.
- Do not share the Telegram bot with untrusted users.
- Prefer branch-based work; do not let the runner commit directly to `main`.
- Keep `gh` authenticated so PR creation works without manual intervention.
- If OpenCode is not configured yet, Hermes can still operate and you can use the repo helper scripts directly.
