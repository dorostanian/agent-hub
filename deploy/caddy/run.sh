#!/usr/bin/env bash
# Starts Caddy with deploy/caddy/Caddyfile (launchd job com.agent-hub.caddy).
# CLOUDFLARE_API_TOKEN comes from the macOS Keychain (fill it with `task caddy:secrets-sync`)
# and stays in Caddy's environment only.
set -euo pipefail
cd "$(dirname "$0")"

if ! CLOUDFLARE_API_TOKEN=$(security find-generic-password -s agent-hub-caddy -a CLOUDFLARE_API_TOKEN -w 2>/dev/null); then
  echo "Missing CLOUDFLARE_API_TOKEN in Keychain. Run: task caddy:secrets-sync" >&2
  exit 1
fi
export CLOUDFLARE_API_TOKEN

exec caddy run --config Caddyfile --adapter caddyfile
