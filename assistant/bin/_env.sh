#!/bin/bash
# Shared settings for the assistant scripts. Sourced, not run.
# Override any value in the environment or in assistant/assistant.env (gitignored).

ASSISTANT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=/dev/null
[ -f "$ASSISTANT_DIR/assistant.env" ] && . "$ASSISTANT_DIR/assistant.env"

: "${AGENT_HUB_DIR:=$(cd "$ASSISTANT_DIR/.." && pwd)}"
: "${ASSISTANT_SESSION:=claude}"
: "${ASSISTANT_CWD:=$HOME/workspace}"
: "${AGENT_PROVIDER:=claude}"
case "$AGENT_PROVIDER" in
  claude) : "${AGENT_CMD:=claude --dangerously-skip-permissions}" ;;
  opencode) : "${AGENT_CMD:=opencode}" ;;
  codex) : "${AGENT_CMD:=$(python3 "$AGENT_HUB_DIR/services/node/node/providers.py" codex "$ASSISTANT_DIR")}" ;;
  # ends in -i: assistant-session appends the boot prompt
  copilot) : "${AGENT_CMD:=$(python3 "$AGENT_HUB_DIR/services/node/node/providers.py" copilot "$ASSISTANT_DIR")}" ;;
  *) echo "Unknown AGENT_PROVIDER: $AGENT_PROVIDER" >&2; exit 2 ;;
esac
# The app's provider choice survives launchd restarts. Values are written by the node.
PROVIDER_STATE="$ASSISTANT_DIR/provider-state.json"
if [ -f "$PROVIDER_STATE" ]; then
  saved=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("command", ""))' "$PROVIDER_STATE")
  [ -n "$saved" ] && AGENT_CMD="$saved"
  AGENT_PROVIDER=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1])).get("active", "claude"))' "$PROVIDER_STATE")
fi
: "${AGENT_TRANSCRIPTS_DIR:=$HOME/.claude/projects/${ASSISTANT_CWD//[^A-Za-z0-9]/-}}"
: "${ASSISTANT_STATE_DIR:=$HOME/.local/state/assistant}"
: "${COMPACT_AT:=220000}"
: "${COMPACT_MIN_GAP:=3600}"
# Fresh chat instead of /compact (assistant-compact); 0 turns it off for a host. COMPACT_AT stays the fallback.
: "${ASSISTANT_RESTART_INSTEAD_OF_COMPACT:=1}"
: "${RESTART_AT:=150000}"
HUB_BIN="$AGENT_HUB_DIR/services/node/bin"

# launchd starts with a bare PATH: add the usual tool dirs, the newest nvm node and the hub-* scripts.
NVM_BIN=$(find "$HOME/.nvm/versions/node" -maxdepth 2 -name bin -type d 2>/dev/null | sort -V | tail -1)
PATH="${ASSISTANT_PATH_EXTRA:+$ASSISTANT_PATH_EXTRA:}$HUB_BIN${NVM_BIN:+:$NVM_BIN}:$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin"
export PATH AGENT_HUB_DIR ASSISTANT_DIR ASSISTANT_SESSION ASSISTANT_CWD AGENT_CMD AGENT_TRANSCRIPTS_DIR ASSISTANT_STATE_DIR COMPACT_AT COMPACT_MIN_GAP ASSISTANT_RESTART_INSTEAD_OF_COMPACT RESTART_AT
mkdir -p "$ASSISTANT_STATE_DIR"
