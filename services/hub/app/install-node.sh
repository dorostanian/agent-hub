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

# value of KEY in an env file, empty when missing
get_env() { sed -n "s/^$2=//p" "$1" 2>/dev/null | head -1; }

# root without a prompt: as root, or sudo that needs no typing
can_root() { [ "$(id -u)" = 0 ] || sudo -n true 2>/dev/null; }
as_root() { if [ "$(id -u)" = 0 ]; then "$@"; else sudo -n "$@"; fi; }

STT_HOME="${STT_HOME:-$HOME/.local/share/agent-hub}"
WHISPER_URL="${WHISPER_URL:-https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-base.bin}"

# first whisper.cpp binary found: PATH, Homebrew, then our own build
find_whisper() {
  local b
  for b in "$(command -v whisper-cli 2>/dev/null)" "$(command -v whisper-cpp 2>/dev/null)" \
    /opt/homebrew/bin/whisper-cli /usr/local/bin/whisper-cli \
    "$STT_HOME/whisper.cpp/build/bin/whisper-cli" "$STT_HOME/whisper.cpp/build/bin/main"; do
    [ -n "$b" ] && [ -x "$b" ] && {
      printf '%s' "$b"
      return 0
    }
  done
  return 1
}

# speech to text for voice notes: ffmpeg + whisper.cpp + a multilingual model; never fails the install
setup_stt() {
  local os="$1" env="$2" model bin pkgs=()
  if [ -n "$(get_env "$env" PARAKEET_DIR)" ] && [ -x "$(get_env "$env" PARAKEET_DIR)/.venv/bin/python" ]; then
    say "   Parakeet is set (PARAKEET_DIR), whisper.cpp stays the fallback"
  fi
  command -v ffmpeg >/dev/null 2>&1 || pkgs+=(ffmpeg)
  if [ "$os" = mac ]; then
    find_whisper >/dev/null || pkgs+=(whisper-cpp)
    if [ ${#pkgs[@]} -gt 0 ]; then
      if command -v brew >/dev/null 2>&1; then
        brew install -q "${pkgs[@]}" </dev/null || say "   brew install ${pkgs[*]} failed"
      else
        say "   no Homebrew: install it, then brew install ${pkgs[*]}"
      fi
    fi
  else
    find_whisper >/dev/null || {
      command -v cmake >/dev/null 2>&1 || pkgs+=(cmake)
      command -v g++ >/dev/null 2>&1 || pkgs+=(g++ make)
    }
    if [ ${#pkgs[@]} -gt 0 ]; then
      local pm=""
      if command -v apt-get >/dev/null 2>&1; then
        pm=apt-get
      elif command -v dnf >/dev/null 2>&1; then
        pm=dnf
        pkgs=("${pkgs[@]/#ffmpeg/ffmpeg-free}")
        pkgs=("${pkgs[@]/#g++/gcc-c++}")
      fi
      if [ -z "$pm" ]; then
        say "   no apt-get or dnf: install ${pkgs[*]} yourself"
      elif ! can_root; then
        say "   sudo asks for a login, so run: sudo $pm install -y ${pkgs[*]}"
      elif [ "$pm" = apt-get ]; then
        as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${pkgs[@]}" </dev/null >/dev/null 2>&1 ||
          { as_root apt-get update -q </dev/null >/dev/null 2>&1 &&
            as_root env DEBIAN_FRONTEND=noninteractive apt-get install -y -q "${pkgs[@]}" </dev/null >/dev/null 2>&1; } ||
          say "   apt-get install ${pkgs[*]} failed"
      else
        as_root dnf install -y -q "${pkgs[@]}" </dev/null >/dev/null 2>&1 || say "   dnf install ${pkgs[*]} failed"
      fi
    fi
    if ! find_whisper >/dev/null && command -v cmake >/dev/null 2>&1 && command -v g++ >/dev/null 2>&1; then
      say "   building whisper.cpp in $STT_HOME/whisper.cpp (a few minutes)"
      mkdir -p "$STT_HOME"
      if [ -d "$STT_HOME/whisper.cpp/.git" ] || git clone -q --depth 1 https://github.com/ggml-org/whisper.cpp "$STT_HOME/whisper.cpp"; then
        (cd "$STT_HOME/whisper.cpp" &&
          cmake -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DWHISPER_BUILD_TESTS=OFF >/dev/null &&
          cmake --build build -j "$(nproc 2>/dev/null || echo 2)" --target whisper-cli >/dev/null) ||
          say "   whisper.cpp build failed"
      fi
    fi
  fi

  model=$(get_env "$env" WHISPER_MODEL)
  if [ -z "$model" ] || [ ! -s "$model" ]; then
    model="$STT_HOME/models/ggml-base.bin"
    if [ ! -s "$model" ]; then
      say "   downloading whisper model (ggml-base, multilingual, 148 MB)"
      mkdir -p "$(dirname "$model")"
      if curl -fsSL -o "$model.part" "$WHISPER_URL"; then
        mv "$model.part" "$model"
      else
        rm -f "$model.part"
        say "   model download failed: curl -L -o $model $WHISPER_URL"
      fi
    fi
    [ -s "$model" ] && set_env "$env" WHISPER_MODEL "$model"
  fi
  if bin=$(find_whisper); then
    [ -n "$(get_env "$env" WHISPER_BIN)" ] || set_env "$env" WHISPER_BIN "$bin"
  fi
  check_stt "$env"
}

# self-test: a 1 s tone through ffmpeg and whisper.cpp; names the missing piece otherwise
check_stt() {
  local env="$1" model bin tmp
  model=$(get_env "$env" WHISPER_MODEL)
  bin=$(get_env "$env" WHISPER_BIN)
  [ -n "$bin" ] || bin=$(find_whisper || true)
  local fix="see Voice in $DIR/README.md, then run the installer again"
  command -v ffmpeg >/dev/null 2>&1 || {
    say "STT not ready: ffmpeg missing ($fix)"
    return 0
  }
  [ -n "$bin" ] && [ -x "$bin" ] || {
    say "STT not ready: whisper.cpp (whisper-cli) missing ($fix)"
    return 0
  }
  [ -n "$model" ] && [ -s "$model" ] || {
    say "STT not ready: whisper model missing, set WHISPER_MODEL in $env ($fix)"
    return 0
  }
  tmp=$(mktemp -d)
  if ffmpeg -loglevel error -f lavfi -i "sine=frequency=440:duration=1" -ar 16000 -ac 1 "$tmp/t.wav" </dev/null &&
    "$bin" -m "$model" -l auto -nt -np -f "$tmp/t.wav" </dev/null >/dev/null 2>&1; then
    say "STT ready ($bin, $model)"
  else
    say "STT not ready: test run failed, try: $bin -m $model -f <file.wav>"
  fi
  rm -rf "$tmp"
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
  say "     UX skills from assistant/skills (assistant/install-skills.sh)"
  if [ "$os" = mac ]; then
    say "     speech to text: ffmpeg + whisper.cpp (brew), whisper model in $STT_HOME/models"
  else
    say "     speech to text: ffmpeg (sudo only without a prompt), whisper.cpp built in $STT_HOME, model in $STT_HOME/models"
  fi
  if [ "$os" = mac ]; then
    say "  4. launchd job $LABEL (~/Library/LaunchAgents), started now and at login"
  else
    say "  4. systemd user service $UNIT, started now and at boot (linger)"
    say "     and the assistant compact timer (assistant/install.sh compact, every 5 min)"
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
  bash "$DIR/assistant/install-skills.sh" || say "   UX skills not installed: run $DIR/assistant/install-skills.sh"
  say "Speech to text"
  setup_stt "$os" "$env" || say "STT not ready: setup stopped early, see Voice in $DIR/README.md"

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
    # launchd jobs are macOS only: the compact timer (fresh restart instead of compaction) is a systemd unit here
    bash "$DIR/assistant/install.sh" compact || say "   assistant compact timer not installed: run $DIR/assistant/install.sh compact"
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
