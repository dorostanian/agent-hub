#!/usr/bin/env bash
# Installs (or removes) the root helper on this host: a root daemon that runs only the exact
# commands in its allowlist, each after the user approved it in the app with the PIN
# (services/node/node/root_helper.py). Run once with sudo, from a checkout you trust:
#
#   sudo deploy/root-helper.sh install --key <hub public key> [--host <node name>]
#   sudo deploy/root-helper.sh uninstall
#
# The key is shown in the app (Settings, Agent-hub, Devices, Root helper) with this command
# filled in. The helper is copied to a root-owned folder and runs from there, never from the
# repo. The allowlist starts empty: add actions to $DIR/config.json as root (read on every
# request, no restart). Re-running install keeps the allowlist and updates code, key and host.
set -euo pipefail
DIR=/usr/local/lib/agent-hub-root
SOCK=/var/run/agent-hub-root.sock
LABEL=com.agent-hub.root-helper
PLIST=/Library/LaunchDaemons/$LABEL.plist
UNIT=/etc/systemd/system/agent-hub-root.service
REPO=$(cd "$(dirname "$0")/.." && pwd)
PY=${PYTHON:-/usr/bin/python3}

usage() { sed -n '6,7p' "$0" | sed 's/^# *//'; exit 2; }
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
cmd=${1:-}; shift || true
key="" host="" user=${SUDO_USER:-}
while [ $# -gt 0 ]; do
  case $1 in
    --key) key=$2; shift 2 ;;
    --host) host=$2; shift 2 ;;
    --user) user=$2; shift 2 ;;
    *) usage ;;
  esac
done

stop() {
  if [ "$(uname)" = Darwin ]; then
    launchctl bootout "system/$LABEL" 2>/dev/null || true
  elif [ -f "$UNIT" ]; then
    systemctl disable --now agent-hub-root 2>/dev/null || true
  fi
}

case $cmd in
  uninstall)
    stop
    rm -f "$PLIST" "$UNIT" "$SOCK"
    [ "$(uname)" = Darwin ] || systemctl daemon-reload 2>/dev/null || true
    rm -rf "$DIR"
    echo "root helper removed"
    exit 0 ;;
  install) ;;
  *) usage ;;
esac

[ -n "$key" ] || usage
[ -n "$user" ] && [ "$user" != root ] || { echo "--user <login of the node> (not root)"; exit 1; }
if [ -z "$host" ]; then
  host=$(sed -n 's/^NODE_NAME=//p' "$REPO/services/node/.env" 2>/dev/null | tr -d "\"' " | tail -1)
fi
[ -n "$host" ] || { echo "--host <node name> (no NODE_NAME in services/node/.env)"; exit 1; }
[ -x "$PY" ] || { echo "no $PY (set PYTHON=/path/to/python3, 3.9 or newer)"; exit 1; }

install -d -m 0700 -o root "$DIR"
install -m 0600 -o root "$REPO/services/node/node/root_helper.py" "$DIR/root_helper.py"
"$PY" -I - "$DIR/config.json" "$host" "$user" "$key" <<'EOF'
import base64, json, os, sys
path, host, user, key = sys.argv[1:]
try:
    ok = len(base64.b64decode(key, validate=True)) == 32
except ValueError:
    ok = False
if not ok:
    sys.exit("the key is not an Ed25519 public key (32 bytes, base64)")
cfg = {"actions": {}}
if os.path.exists(path):
    with open(path) as f:
        cfg = json.load(f)
cfg.update(host=host, user=user, hub_key=key)
fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(cfg, f, indent=2)
os.replace(path + ".tmp", path)
print(f"allowlist: {len(cfg.get('actions') or {})} action(s)")
EOF

stop
if [ "$(uname)" = Darwin ]; then
  cat >"$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>$PY</string><string>-I</string><string>$DIR/root_helper.py</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>/var/log/agent-hub-root.log</string>
  <key>StandardErrorPath</key><string>/var/log/agent-hub-root.log</string>
</dict>
</plist>
EOF
  chown root:wheel "$PLIST"; chmod 0644 "$PLIST"
  launchctl bootstrap system "$PLIST"
  logs="/var/log/agent-hub-root.log"
else
  cat >"$UNIT" <<EOF
[Unit]
Description=agent-hub root helper (allowlisted commands approved in the app)

[Service]
ExecStart=$PY -I $DIR/root_helper.py
Restart=always

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable --now agent-hub-root
  logs="journalctl -u agent-hub-root"
fi
for _ in $(seq 50); do [ -S "$SOCK" ] && break; sleep 0.1; done
[ -S "$SOCK" ] || { echo "the helper did not start, see $logs"; exit 1; }
echo "root helper running for $host (socket $SOCK, owner $user), logs: $logs"
cat <<EOF
Allow a command (as root, exact argv, absolute path, no shell): edit $DIR/config.json, e.g.
  "actions": {"restart-tailscale": {"label": "Restart tailscaled",
    "argv": ["/bin/launchctl", "kickstart", "-k", "system/com.tailscale.tailscaled"], "timeout": 60}}
The assistant asks with: hub-root run restart-tailscale --reason "..."
EOF
