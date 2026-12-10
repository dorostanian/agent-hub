#!/usr/bin/env bash
# Standby watcher (one loop per promotable node, not on the hub). Promotes this node when the
# hub has been unreachable for FAILOVER_DOWN_MIN minutes AND the R2 lease has expired. Ordering:
# each host waits rank*60 s (FAILOVER_ORDER, unlisted hosts last) plus 0-30 s jitter, then
# re-checks; the lease write is conditional, so only one node can win even if two try at once.
#   watch.sh           loop (launchd/systemd)
#   watch.sh --once    one check, for tests
. "$(dirname "$0")/lib.sh"
require_on
promotable || die "$HOST may not become hub"
need curl uv tailscale
load_kit
suffix=$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["MagicDNSSuffix"])')
URL="https://${STABLE_SERVICE#svc:}.$suffix/healthz"
rank=0; i=0; found=""
for h in $FAILOVER_ORDER; do [ "$h" = "$HOST" ] && { rank=$i; found=1; }; i=$((i + 1)); done
[ -z "$found" ] && rank=$i
down_since=""
lease_free() {
  (cd "$REPO/services/hub" && uv run --extra failover python -m app.lease show) |
    python3 -c 'import json,sys,time;d=json.load(sys.stdin);sys.exit(0 if d is None or d["expires_at"]<=time.time() else 1)'
}
while true; do
  if curl -fsS -m 10 "$URL" >/dev/null 2>&1; then
    down_since=""
  else
    now=$(date +%s); down_since="${down_since:-$now}"
    if [ $((now - down_since)) -ge $((FAILOVER_DOWN_MIN * 60)) ] && lease_free; then
      sleep $((rank * 60 + RANDOM % 30))
      if ! curl -fsS -m 10 "$URL" >/dev/null 2>&1 && lease_free; then
        echo "$(date) hub down ${FAILOVER_DOWN_MIN}+ min and lease expired: promoting $HOST"
        "$FO/promote.sh" && exit 0
      fi
    fi
  fi
  [ "${1:-}" = "--once" ] && exit 0
  sleep 30
done
