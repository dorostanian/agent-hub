#!/usr/bin/env bash
# Builds Caddy with the cloudflare DNS module and a patched caddy-tailscale (needs go; xcaddy runs via go run).
# The patch makes tailscale_auth keep one local API client: upstream built a new client, with a keep-alive
# connection that is never closed, on every request and ran out of ports after about 55 hours.
# Usage: deploy/caddy/build.sh [output]   (default ./caddy.new), then mv it over ~/.local/bin/caddy
# and `launchctl kickstart -k gui/$(id -u)/com.agent-hub.caddy`.
set -euo pipefail
out=${1:-caddy.new}
case $out in /*) ;; *) out=$PWD/$out ;; esac
cd "$(dirname "$0")"
CADDY=v2.11.7
TS_PLUGIN=v0.0.0-20260826180304-de41b249af4f

work=$(mktemp -d)
trap 'chmod -R u+w "$work"; rm -rf "$work"' EXIT
src=$(go mod download -json "github.com/tailscale/caddy-tailscale@$TS_PLUGIN" | sed -n 's/.*"Dir": "\(.*\)",/\1/p')
cp -R "$src" "$work/caddy-tailscale"
chmod -R u+w "$work/caddy-tailscale"
patch -d "$work/caddy-tailscale" -p1 < patches/caddy-tailscale-auth.patch

go run github.com/caddyserver/xcaddy/cmd/xcaddy@v0.4.7 build "$CADDY" \
  --with github.com/caddy-dns/cloudflare@v0.2.4 \
  --with "github.com/tailscale/caddy-tailscale=$work/caddy-tailscale" \
  --output "$out"
echo "built $out"
