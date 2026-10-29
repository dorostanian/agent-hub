#!/bin/bash
# Renders the launchd templates into ~/Library/LaunchAgents and (re)loads them. Safe to run again.
# Usage: assistant/install.sh [name ...]   e.g. install.sh session compact (default: all)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/.." && pwd)"
agents="$HOME/Library/LaunchAgents"
domain="gui/$(id -u)"
mkdir -p "$agents" "$HOME/Library/Logs/agent-hub-assistant"
chmod +x "$here"/bin/assistant-*

if [ $# -gt 0 ]; then
  templates=()
  for n in "$@"; do templates+=("$here/launchd/com.agent-hub.assistant-$n.plist"); done
else
  templates=("$here"/launchd/com.agent-hub.assistant-*.plist)
fi

for tpl in "${templates[@]}"; do
  [ -f "$tpl" ] || { echo "no template: $tpl" >&2; exit 1; }
  label="$(basename "$tpl" .plist)"
  dest="$agents/$label.plist"
  rendered="$(sed -e "s#__HOME__#$HOME#g" -e "s#__REPO__#$repo#g" "$tpl")"

  if [ -f "$dest" ] && [ "$rendered" = "$(cat "$dest")" ] && launchctl print "$domain/$label" >/dev/null 2>&1; then
    echo "unchanged  $label"
    continue
  fi
  printf '%s\n' "$rendered" >"$dest"
  launchctl bootout "$domain/$label" 2>/dev/null || true
  launchctl bootstrap "$domain" "$dest"
  echo "loaded     $label"
done
