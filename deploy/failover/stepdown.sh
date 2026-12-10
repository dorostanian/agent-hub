#!/usr/bin/env bash
# Hands the hub off cleanly (task hub:stepdown, on the current hub): stop the hub, let
# Litestream ship the last WAL, last media + bundle copy, stop serving the Tailscale Service,
# release the lease so another node can promote at once.
. "$(dirname "$0")/lib.sh"
require_on
need aws rclone age uv tailscale
load_kit
launchctl bootout "gui/$(id -u)/com.agent-hub.hub" 2>/dev/null || systemctl --user stop agent-hub-hub 2>/dev/null || true
sleep 5  # Litestream ships the last WAL frames (about 1 s behind)
"$FO/replicate.sh" || echo "replicate failed, media may lag up to 60 s" >&2
"$FO/service.sh" stop
tailscale serve drain "$STABLE_SERVICE" 2>/dev/null || true
tailscale serve clear "$STABLE_SERVICE" 2>/dev/null || true
(cd "$REPO/services/hub" && uv run --extra failover python -m app.lease release) || echo "lease not held by $HOST" >&2
echo "stepped down: run task hub:promote on the next hub"
