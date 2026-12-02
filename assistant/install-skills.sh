#!/usr/bin/env bash
# Copies the skills vendored in assistant/skills into Claude Code's skills folder (~/.claude/skills).
# Touches only those folders and leaves one alone when it is already identical. Safe to run again.
# Skips when Claude Code is not set up here (no ~/.claude). Env: SKILLS_DIR overrides the target.
# Run by the node installer and deploy/update-node.sh, which only warn when it fails.
set -uo pipefail
src="$(cd "$(dirname "$0")" && pwd)/skills"
dest="${SKILLS_DIR:-$HOME/.claude/skills}"
if [ -z "${SKILLS_DIR:-}" ] && [ ! -d "$HOME/.claude" ]; then
  echo "skills skipped (no ~/.claude)"
  exit 0
fi
mkdir -p "$dest" || exit 1
rc=0
for d in "$src"/*/; do
  d="${d%/}"
  name="$(basename "$d")"
  diff -rq "$d" "$dest/$name" >/dev/null 2>&1 && continue
  if rm -rf "${dest:?}/$name" && cp -R "$d" "$dest/$name"; then
    echo "skill installed  $name"
  else
    echo "skill not installed: $name" >&2
    rc=1
  fi
done
exit $rc
