#!/usr/bin/env bash
# Guards Caddy against leaked loopback sockets (launchd jobs com.agent-hub.caddy-watch every 5 min
# and com.agent-hub.caddy-restart daily at 04:00).
#   caddy-watch.sh            count Caddy's TCP sockets; above THRESHOLD restart Caddy and notify t4
#   caddy-watch.sh restart    restart Caddy now and check it answers (daily job)
# Env: THRESHOLD (default 3000), DRY_RUN=1 (print only), NOTIFY=0 (restart without the alert).
# A healthy Caddy holds well under 200 sockets; a leak grows ~4-15 per minute until the ephemeral
# ports run out (about 55 h), so 3000 is reached long before anything breaks.
set -uo pipefail

LABEL=com.agent-hub.caddy
THRESHOLD=${THRESHOLD:-3000}
NOTIFY_BIN="$(cd "$(dirname "$0")/.." && pwd)/services/node/bin/hub-notify"
DOMAIN=${HUB_DOMAIN:-agent.neuroship.nl}
export PATH="/usr/sbin:/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

say() { echo "$(date '+%F %T') $*"; }

restart() {
  if [ "${DRY_RUN:-0}" = 1 ]; then say "dry run: would kickstart $LABEL"; return 0; fi
  launchctl kickstart -k "gui/$(id -u)/$LABEL" || { say "kickstart failed"; return 1; }
  # up again when it answers on 8449 (any HTTP status, 401 included, proves TLS and the proxy)
  for _ in $(seq 1 30); do
    sleep 2
    code=$(curl -sk -o /dev/null -m 5 -w '%{http_code}' --resolve "$DOMAIN:8449:127.0.0.1" "https://$DOMAIN:8449/" 2>/dev/null)
    if [ "${code:-000}" != 000 ]; then say "caddy restarted, answers HTTP $code"; return 0; fi
  done
  say "caddy restarted but does not answer on 8449"
  return 1
}

if [ "${1:-}" = restart ]; then
  restart
  exit $?
fi

pids=$(pgrep -x caddy | paste -sd, -)
if [ -z "$pids" ]; then say "caddy not running (launchd keeps it alive), nothing to count"; exit 0; fi
n=$(lsof -nP -a -p "$pids" -iTCP 2>/dev/null | tail -n +2 | wc -l | tr -d ' ')
if [ "$n" -le "$THRESHOLD" ]; then say "ok: $n tcp sockets (limit $THRESHOLD)"; exit 0; fi

say "$n tcp sockets above $THRESHOLD, restarting caddy"
restart; rc=$?
if [ "${DRY_RUN:-0}" != 1 ] && [ "${NOTIFY:-1}" != 0 ]; then
  if [ "$rc" = 0 ]; then
    msg="Caddy held <b>$n</b> TCP sockets (limit $THRESHOLD), so the watch job restarted it and the hub answers again."
  else
    msg="Caddy held <b>$n</b> TCP sockets (limit $THRESHOLD). The watch job restarted it but it does not answer on :8449 yet, check <code>~/Library/Logs/agent-hub/caddy.log</code>."
  fi
  "$NOTIFY_BIN" "$msg" --thread t4 || say "hub-notify failed"
fi
exit $rc
