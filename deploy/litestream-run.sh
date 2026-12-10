#!/usr/bin/env bash
# Runs litestream with deploy/litestream.yml and the R2 credentials from the login Keychain
# (service agent-hub-litestream, accounts R2_ACCOUNT_ID = full endpoint URL, R2_ACCESS_KEY_ID,
# R2_SECRET_ACCESS_KEY, R2_BUCKET). Used by launchd job com.agent-hub.litestream.
#   litestream-run.sh                         replicate (default)
#   litestream-run.sh restore -o /tmp/x.db    any litestream subcommand; -config is added
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
export HUB_DB="${HUB_DB:-$REPO/services/hub/data/hub.db}"
# replica path: "hub" until a failover; promote.sh writes hub/e<epoch> to data/.r2_path
R2_PATH="${R2_PATH:-$(cat "$REPO/services/hub/data/.r2_path" 2>/dev/null || echo hub)}"
export R2_PATH
for k in R2_ACCOUNT_ID R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_BUCKET; do
  [ -n "${!k:-}" ] && continue  # already set (promote kit on a failover hub)
  v=$(security find-generic-password -s agent-hub-litestream -a "$k" -w) || { echo "keychain: $k missing" >&2; exit 1; }
  export "$k=$v"
done

cmd="${1:-replicate}"
[ $# -gt 0 ] && shift
exec litestream "$cmd" -config "$REPO/deploy/litestream.yml" "$@"
