#!/usr/bin/env bash
# Shared helpers for the failover scripts. Source it; sets REPO, DATA, HOST and loads settings.
set -euo pipefail
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DATA="$REPO/services/hub/data"
FO="$REPO/deploy/failover"
# shellcheck source=/dev/null
[ -f "$FO/failover.local.env" ] && . "$FO/failover.local.env"
# shellcheck source=/dev/null
. "$FO/failover.env"
HOST="${HUB_FAILOVER_NAME:-$(hostname -s)}"

die() { echo "failover: $*" >&2; exit 1; }

require_on() {
  case "$HUB_FAILOVER" in 1|true|yes|on) ;; *) die "HUB_FAILOVER is off (set it in deploy/failover/failover.local.env)";; esac
}

need() { for t in "$@"; do command -v "$t" >/dev/null || die "missing tool: $t"; done; }

# May this host become hub? Deny wins over allow.
promotable() {
  local h="${1:-$HOST}"
  for d in $FAILOVER_DENY; do [ "$d" = "$h" ] && return 1; done
  [ -z "$FAILOVER_ALLOW" ] && return 0
  for a in $FAILOVER_ALLOW; do [ "$a" = "$h" ] && return 0; done
  return 1
}

# Promote kit: R2 creds and rclone crypt password. macOS Keychain service agent-hub-promote,
# Linux ~/.config/agent-hub/promote.env (mode 600). Values are never printed.
load_kit() {
  local keys="R2_ACCOUNT_ID R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_BUCKET MEDIA_CRYPT_PASS"
  if [ "$(uname)" = Darwin ]; then
    for k in $keys; do
      v=$(security find-generic-password -s agent-hub-promote -a "$k" -w 2>/dev/null) || die "kit: $k missing (task hub:kit-install)"
      export "$k=$v"
    done
  else
    local f="$HOME/.config/agent-hub/promote.env"
    [ -f "$f" ] || die "kit: $f missing (task hub:kit-install)"
    set -a; . "$f"; set +a
  fi
  export AWS_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID" AWS_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY" AWS_DEFAULT_REGION=auto
  # rclone remotes from env: r2 (plain) and r2c (crypt on r2:<bucket>/media)
  export RCLONE_CONFIG_R2_TYPE=s3 RCLONE_CONFIG_R2_PROVIDER=Cloudflare \
    RCLONE_CONFIG_R2_ACCESS_KEY_ID="$R2_ACCESS_KEY_ID" RCLONE_CONFIG_R2_SECRET_ACCESS_KEY="$R2_SECRET_ACCESS_KEY" \
    RCLONE_CONFIG_R2_ENDPOINT="$R2_ACCOUNT_ID" RCLONE_CONFIG_R2C_TYPE=crypt \
    RCLONE_CONFIG_R2C_REMOTE="r2:$R2_BUCKET/media"
  RCLONE_CONFIG_R2C_PASSWORD="$(rclone obscure "$MEDIA_CRYPT_PASS")"
  export RCLONE_CONFIG_R2C_PASSWORD
}

s3() { aws --endpoint-url "$R2_ACCOUNT_ID" s3 "$@"; }

# Lease state as JSON from R2 (empty when none)
lease_json() { s3 cp "s3://$R2_BUCKET/lease.json" - 2>/dev/null || true; }
