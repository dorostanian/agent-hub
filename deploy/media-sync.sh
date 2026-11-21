#!/usr/bin/env bash
# Copies hub media to the standby hub over ssh (failover phase 1). launchd job
# com.agent-hub.media-sync runs it every 60 s. Settings in deploy/.standby (not in git):
#   STANDBY=user@host                    ssh target of the standby hub
#   STANDBY_DATA=agent-hub/services/hub/data   hub data dir on the standby
#   media-sync.sh          rsync media/ (no deletes, so a bad local state never wipes the copy)
#   media-sync.sh --keys   also copy the 3 key files once (root_signing.pem, secret_drop.key,
#                          vapid_private.pem), mode 600
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
DATA="$REPO/services/hub/data"
# shellcheck source=/dev/null
. "$REPO/deploy/.standby"
: "${STANDBY:?set STANDBY in deploy/.standby}" "${STANDBY_DATA:?set STANDBY_DATA in deploy/.standby}"
SSH="ssh -o BatchMode=yes -o ConnectTimeout=10"

rsync -a --partial -e "$SSH" "$DATA/media/" "$STANDBY:$STANDBY_DATA/media/"

if [ "${1:-}" = "--keys" ]; then
  rsync -a --chmod=F600 -e "$SSH" \
    "$DATA/root_signing.pem" "$DATA/secret_drop.key" "$DATA/vapid_private.pem" \
    "$STANDBY:$STANDBY_DATA/"
fi
