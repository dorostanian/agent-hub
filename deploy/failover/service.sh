#!/usr/bin/env bash
# Start or stop the hub, Litestream and the replicate job on this host.
# macOS: launchd agents com.agent-hub.{hub,litestream,replicate}. Linux: systemd --user units.
#   service.sh start | stop
. "$(dirname "$0")/lib.sh"
UNITS="hub litestream replicate"
cmd() {
  case "$1" in
    hub) echo "cd $REPO/services/hub && exec uv run --extra failover uvicorn app.main:app --host 127.0.0.1 --port 8790";;
    litestream) echo "exec $REPO/deploy/litestream-run.sh";;
    replicate) echo "while true; do $FO/replicate.sh; sleep 60; done";;
  esac
}
if [ "$(uname)" = Darwin ]; then
  for u in $UNITS; do
    label="com.agent-hub.$u"; plist="$HOME/Library/LaunchAgents/$label.plist"
    if [ "$1" = stop ]; then launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true; continue; fi
    if [ ! -f "$plist" ]; then
      mkdir -p "$HOME/Library/Logs/agent-hub"
      cat > "$plist" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>Label</key><string>$label</string>
<key>ProgramArguments</key><array><string>/bin/bash</string><string>-c</string><string>$(cmd "$u")</string></array>
<key>EnvironmentVariables</key><dict><key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
<key>RunAtLoad</key><true/><key>KeepAlive</key><true/>
<key>StandardOutPath</key><string>$HOME/Library/Logs/agent-hub/$u.log</string>
<key>StandardErrorPath</key><string>$HOME/Library/Logs/agent-hub/$u.log</string>
</dict></plist>
PL
    fi
    launchctl bootstrap "gui/$(id -u)" "$plist" 2>/dev/null || launchctl kickstart -k "gui/$(id -u)/$label"
  done
else
  for u in $UNITS; do
    if [ "$1" = stop ]; then systemctl --user stop "agent-hub-$u" 2>/dev/null || true; continue; fi
    systemd-run --user --unit "agent-hub-$u" --property=Restart=always /bin/bash -c "$(cmd "$u")"
  done
fi
