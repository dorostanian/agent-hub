#!/bin/bash
# Shared settings for the assistant scripts. Sourced, not run.
# Override any value in the environment or in assistant/assistant.env (gitignored).

ASSISTANT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
[ -f "$ASSISTANT_DIR/assistant.env" ] && . "$ASSISTANT_DIR/assistant.env"

: "${AGENT_HUB_DIR:=$(cd "$ASSISTANT_DIR/.." && pwd)}"
: "${ASSISTANT_SESSION:=claude}"
: "${ASSISTANT_CWD:=$HOME/workspace}"
: "${AGENT_CMD:=claude --dangerously-skip-permissions}"
: "${AGENT_TRANSCRIPTS_DIR:=$HOME/.claude/projects/${ASSISTANT_CWD//[^A-Za-z0-9]/-}}"
: "${ASSISTANT_STATE_DIR:=$HOME/.local/state/assistant}"
: "${COMPACT_AT:=120000}"
HUB_BIN="$AGENT_HUB_DIR/services/node/bin"

# launchd starts with a bare PATH: add the usual tool dirs, the newest nvm node and the hub-* scripts.
NVM_BIN=$(find "$HOME/.nvm/versions/node" -maxdepth 2 -name bin -type d 2>/dev/null | sort -V | tail -1)
PATH="${ASSISTANT_PATH_EXTRA:+$ASSISTANT_PATH_EXTRA:}$HUB_BIN${NVM_BIN:+:$NVM_BIN}:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PATH AGENT_HUB_DIR ASSISTANT_DIR ASSISTANT_SESSION ASSISTANT_CWD AGENT_CMD AGENT_TRANSCRIPTS_DIR ASSISTANT_STATE_DIR COMPACT_AT
mkdir -p "$ASSISTANT_STATE_DIR"
