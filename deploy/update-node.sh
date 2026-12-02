#!/usr/bin/env bash
# Updates this laptop's checkout and node: fast-forward pull, then uv sync, tests and a restart of
# the launchd job (com.agent-hub.node) when node code changed. Prints the new commits and any
# changed rules or config, so the assistant can adapt its instructions. Every run also copies the
# UX skills (assistant/install-skills.sh, warns only). Never pushes, never
# touches services/node/.env or commands.json. Exit 1 when the fetch, pull or tests fail.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
# UX skills from assistant/skills; a failure only warns
skills() { bash assistant/install-skills.sh || echo "warning: skills not installed (assistant/install-skills.sh)"; }
git fetch -q || { echo "fetch failed"; exit 1; }
old=$(git rev-parse HEAD)
new=$(git rev-parse '@{u}')
if [ "$old" = "$new" ]; then
  echo "up to date at ${old:0:7}"
  skills
  exit 0
fi
git pull -q --ff-only || { echo "pull failed (local changes or diverged), nothing updated"; exit 1; }
echo "updated ${old:0:7} -> ${new:0:7}"
git log --oneline "$old..$new"
changed=$(git diff --name-only "$old" "$new")
if grep -q '^services/node/' <<<"$changed"; then
  (cd services/node && uv sync -q && uv run pytest -q) | tail -1
  if [ "${PIPESTATUS[0]}" -ne 0 ]; then echo "node tests failed, node not restarted"; exit 1; fi
  if launchctl print "gui/$(id -u)/com.agent-hub.node" >/dev/null 2>&1; then
    launchctl kickstart -k "gui/$(id -u)/com.agent-hub.node" && echo "node restarted"
  else
    echo "node code changed; restart the node yourself (no launchd job com.agent-hub.node)"
  fi
fi
grep -E '^(assistant/|README\.md|services/node/\.env\.example|services/node/bin/)' <<<"$changed" |
  sed 's/^/changed: /'
skills
exit 0
