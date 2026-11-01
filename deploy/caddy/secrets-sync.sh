#!/usr/bin/env bash
# Copy CLOUDFLARE_API_TOKEN (op://assistant/CLOUDFLARE_API_TOKEN/credential) into the macOS
# login Keychain (service agent-hub-caddy), so Caddy starts without a 1Password prompt.
# The value goes from `op read` into `security -i` on stdin: never on argv, never printed.
# Rerun after rotating the token in 1Password.
set -euo pipefail

SERVICE=agent-hub-caddy
NAME=CLOUDFLARE_API_TOKEN

value=$(op read "op://assistant/$NAME/credential")
[ -n "$value" ] || { echo "$NAME is empty in 1Password" >&2; exit 1; }
escaped=${value//\\/\\\\}
escaped=${escaped//\"/\\\"}
printf 'add-generic-password -U -s %s -a %s -w "%s"\n' "$SERVICE" "$NAME" "$escaped" | security -i >/dev/null
echo "$NAME: stored in Keychain ($SERVICE)"
