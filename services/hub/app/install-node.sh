#!/usr/bin/env bash
# Installs or updates an agent-hub node on this machine (macOS or Linux, WSL 2 included).
# Served by the hub at /install.sh with its own URL filled in:
#   curl -fsSL <hub>/install.sh | NODE_NAME=<name> bash
# Safe to run again: updates the checkout, keeps the rest of services/node/.env, restarts the node.
# Env: NODE_NAME (asked when missing), NODE_DESCRIPTION, HUB_URL, AGENT_HUB_DIR, AGENT_HUB_REPO.
# Holds no secrets: the node creates its own token on first start and you approve it in the app.
set -euo pipefail

HUB_URL="${HUB_URL:-__HUB_URL__}"
REPO="${AGENT_HUB_REPO:-git@github.com:dorostanian/agent-hub.git}"
DIR="${AGENT_HUB_DIR:-$HOME/workspace/agent-hub}"
LABEL=com.agent-hub.node
UNIT=agent-hub-node.service

say() { printf '%s\n' "$*"; }
die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

# KEY=value in an env file: replaces the line (also a commented one), else appends it
set_env() {
  python3 - "$1" "$2" "$3" <<'PY'
import re, sys
path, key, val = sys.argv[1:]
lines = open(path).read().splitlines()
pat = re.compile(rf"^#?\s*{key}=")
for i, line in enumerate(lines):
    if pat.match(line):
        lines[i] = f"{key}={val}"
        break
else:
    lines.append(f"{key}={val}")
open(path, "w").write("\n".join(lines) + "\n")
PY
}

ask() {
  local reply=""
  if [ -r /dev/tty ] && { true </dev/tty; } 2>/dev/null; then
    read -r -p "$1" reply </dev/tty || true
  fi
  printf '%s' "$reply"
}

main() {
  local os
  case "$(uname -s)" in
    Darwin) os=mac ;;
    Linux) os=linux ;;
    MINGW* | MSYS* | CYGWIN*)
      die "native Windows is not supported (the node needs tmux and bash). Install WSL 2 in PowerShell as administrator (wsl --install -d Ubuntu), then run this command inside Ubuntu."
      ;;
    *) die "unsupported OS: $(uname -s)" ;;
  esac
  case "$HUB_URL" in
    http://* | https://*) HUB_URL="${HUB_URL%/}" ;;
    *) die "set HUB_URL to the hub address, for example https://hub.example.ts.net:8447" ;;
  esac

  # prerequisites: none are installed for you
  local missing=() c
  for c in git tmux python3 curl uv; do command -v "$c" >/dev/null 2>&1 || missing+=("$c"); done
  if [ ${#missing[@]} -gt 0 ]; then
    say "Missing: ${missing[*]}"
    if [ "$os" = mac ]; then
      say "  brew install git tmux uv"
    else
      say "  sudo apt install -y git tmux python3 curl"
      say "  curl -LsSf https://astral.sh/uv/install.sh | sh"
    fi
    die "install them, then run this again"
  fi
  if [ "$os" = linux ] && ! systemctl --user show-environment >/dev/null 2>&1; then
    die "no systemd user session (in WSL: add [boot] systemd=true to /etc/wsl.conf, run wsl --shutdown in PowerShell, reopen Ubuntu)"
  fi
  local code
  code=$(curl -s -o /dev/null -w '%{http_code}' "$HUB_URL/api/auth/status" || true)
  [ "$code" = 200 ] || die "hub not reachable at $HUB_URL (HTTP ${code:-none}). Is this machine on the tailnet (tailscale up) and its login allowed (HUB_ALLOWED_LOGINS)?"

  local env="$DIR/services/node/.env"
  if [ -z "${NODE_NAME:-}" ] && [ -f "$env" ]; then
    NODE_NAME=$(sed -n 's/^NODE_NAME=//p' "$env" | head -1)
  fi
  [ -n "${NODE_NAME:-}" ] || NODE_NAME=$(ask "Node name (lowercase, unique in the hub): ")
  [[ "${NODE_NAME:-}" =~ ^[a-z0-9_-]{1,32}$ ]] || die "set NODE_NAME (a-z, 0-9, _ or -, at most 32), for example: curl -fsSL $HUB_URL/install.sh | NODE_NAME=studio bash"

  say "Installing agent-hub node \"$NODE_NAME\" for $HUB_URL"
  if [ -d "$DIR/.git" ]; then say "  1. update $DIR (git pull --ff-only)"; else say "  1. clone $REPO into $DIR"; fi
  if [ -f "$env" ]; then say "  2. set NODE_NAME and HUB_URL in $env (other lines kept)"; else say "  2. create $env from .env.example"; fi
  say "  3. uv sync in services/node"
  if [ "$os" = mac ]; then
    say "  4. launchd job $LABEL (~/Library/LaunchAgents), started now and at login"
  else
    say "  4. systemd user service $UNIT, started now and at boot (linger)"
  fi
  say ""

  if [ -d "$DIR/.git" ]; then
    git -C "$DIR" pull -q --ff-only || say "   pull failed (local changes?), keeping the current checkout"
  else
    mkdir -p "$(dirname "$DIR")"
    git clone -q "$REPO" "$DIR" || die "clone failed: ask for access to $REPO or set AGENT_HUB_REPO"
  fi
  [ -f "$env" ] || cp "$DIR/services/node/.env.example" "$env"
  set_env "$env" NODE_NAME "$NODE_NAME"
  set_env "$env" HUB_URL "$HUB_URL"
  [ -z "${NODE_DESCRIPTION:-}" ] || set_env "$env" NODE_DESCRIPTION "$NODE_DESCRIPTION"
  (cd "$DIR/services/node" && uv sync -q </dev/null)

  local uv_bin
  uv_bin=$(command -v uv)
  if [ "$os" = mac ]; then
    local plist="$HOME/Library/LaunchAgents/$LABEL.plist" domain
    domain="gui/$(id -u)"
    mkdir -p "$HOME/Library/LaunchAgents"
    sed -e "s#__REPO__#$DIR#g" -e "s#__HOME__#$HOME#g" -e "s#__UV__#$uv_bin#g" \
      "$DIR/deploy/$LABEL.plist" >"$plist"
    launchctl bootout "$domain/$LABEL" 2>/dev/null || true
    launchctl bootstrap "$domain" "$plist" 2>/dev/null || {
      sleep 2
      launchctl bootstrap "$domain" "$plist"
    }
    say "Node running (log: ~/Library/Logs/agent-hub-node.log)"
  else
    local unit_dir="$HOME/.config/systemd/user"
    mkdir -p "$unit_dir"
    cat >"$unit_dir/$UNIT" <<EOF
[Unit]
Description=agent-hub node
After=network-online.target

[Service]
WorkingDirectory=$DIR/services/node
Environment=PATH=$(dirname "$uv_bin"):$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=$uv_bin run --no-dev agent-hub-node
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
EOF
    systemctl --user daemon-reload
    systemctl --user enable -q "$UNIT"
    systemctl --user restart "$UNIT"
    loginctl enable-linger "$USER" 2>/dev/null || say "   could not enable linger: the node stops at logout (sudo loginctl enable-linger $USER)"
    say "Node running (log: journalctl --user -u ${UNIT%.service})"
  fi

  say ""
  say "Next:"
  say "  - Approve \"New assistant node $NODE_NAME\" in the hub app (or task device:approve on the hub machine)."
  say "  - Test: $DIR/services/node/bin/hub-notify \"test from $NODE_NAME\""
  say "  - Assistant: see $DIR/assistant/README.md (rules.local.md, bin/assistant-session)."
  if [ "$os" = linux ]; then
    say "  - Updates: task node:update, then systemctl --user restart ${UNIT%.service} when node code changed."
  else
    say "  - Updates: task node:update"
  fi
}

main "$@"
