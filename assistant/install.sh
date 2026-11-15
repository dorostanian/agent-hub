#!/bin/bash
# Renders the launchd templates into ~/Library/LaunchAgents and (re)loads them (macOS),
# or the systemd user units in systemd/ into ~/.config/systemd/user (Linux). Safe to run again.
# Usage: assistant/install.sh [name ...]   e.g. install.sh session compact (default: all)
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
repo="$(cd "$here/.." && pwd)"

# Linux: systemd user units from assistant/systemd (only the jobs that have one, today compact).
# Usage: install.sh [name ...] | install.sh --remove [name ...]
if [ "${ASSISTANT_INSTALL_OS:-$(uname -s)}" = Linux ]; then
  units="${ASSISTANT_SYSTEMD_DIR:-$HOME/.config/systemd/user}"
  remove=0
  [ "${1:-}" = --remove ] && { remove=1; shift; }
  if [ $# -gt 0 ]; then names=("$@"); else
    names=()
    for t in "$here"/systemd/agent-hub-assistant-*.timer; do
      n="$(basename "$t" .timer)"
      names+=("${n#agent-hub-assistant-}")
    done
  fi
  mkdir -p "$units" "$HOME/.local/state/agent-hub-assistant"
  chmod +x "$here"/bin/assistant-*
  for n in "${names[@]}"; do
    unit="agent-hub-assistant-$n"
    if [ "$remove" = 1 ]; then
      systemctl --user disable --now "$unit.timer" 2>/dev/null || true
      rm -f "$units/$unit.service" "$units/$unit.timer"
      echo "removed    $unit"
      continue
    fi
    [ -f "$here/systemd/$unit.timer" ] || { echo "no template: $here/systemd/$unit.timer (no Linux unit for $n)" >&2; exit 1; }
    changed=0
    for ext in service timer; do
      rendered="$(sed -e "s#__HOME__#$HOME#g" -e "s#__REPO__#$repo#g" "$here/systemd/$unit.$ext")"
      if [ ! -f "$units/$unit.$ext" ] || [ "$rendered" != "$(cat "$units/$unit.$ext")" ]; then
        printf '%s\n' "$rendered" >"$units/$unit.$ext"
        changed=1
      fi
    done
    if [ "$changed" = 0 ] && systemctl --user is-enabled -q "$unit.timer" 2>/dev/null; then
      echo "unchanged  $unit"
      continue
    fi
    systemctl --user daemon-reload
    systemctl --user enable -q --now "$unit.timer"
    systemctl --user restart "$unit.timer"
    echo "loaded     $unit"
  done
  [ "$remove" = 1 ] && systemctl --user daemon-reload 2>/dev/null || true
  [ "$remove" = 1 ] || loginctl enable-linger "$USER" 2>/dev/null ||
    echo "could not enable linger: timers stop at logout (sudo loginctl enable-linger $USER)" >&2
  exit 0
fi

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
  # the audit reads hub.db, so only the hub host runs it
  if [ "$label" = com.agent-hub.assistant-audit ] && [ ! -f "${HUB_DB:-$repo/services/hub/data/hub.db}" ]; then
    echo "skipped    $label (not the hub host)"
    continue
  fi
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
