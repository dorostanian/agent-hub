#!/usr/bin/env bash
# Makes THIS node the hub (task hub:promote). Refuses unless HUB_FAILOVER=on, this host is
# promotable (failover.env), the kit is installed and the R2 lease is free or expired.
#   promote.sh            normal: refuses while another hub answers or holds the lease
#   promote.sh --force    take the lease even if unexpired (only after Amin says so)
#   promote.sh --dry-run  preflight only, changes nothing
. "$(dirname "$0")/lib.sh"
require_on
promotable || die "$HOST may not become hub (FAILOVER_DENY/FAILOVER_ALLOW)"
need aws rclone age tar uv litestream tailscale curl
load_kit
IDENT="${AGE_IDENTITY:-$HOME/.config/agent-hub/age.key}"
[ -f "$IDENT" ] || die "no age identity at $IDENT (task hub:kit-install)"
FORCE=""; DRY=""
for a in "$@"; do case "$a" in --force) FORCE=--force;; --dry-run) DRY=1;; esac; done
HUBPY() { (cd "$REPO/services/hub" && uv run --extra failover python -m app.lease "$@"); }

STABLE_URL="https://${STABLE_SERVICE#svc:}.$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["MagicDNSSuffix"])')"
if curl -fsS -m 5 "$STABLE_URL/healthz" 2>/dev/null | grep -q '"writer": *true\|"ok": *true'; then
  [ -n "$FORCE" ] || die "a hub still answers at $STABLE_URL: run task hub:stepdown there first"
fi
echo "lease now: $(HUBPY show)"
[ -n "$DRY" ] && { echo "dry run: preflight ok on $HOST"; exit 0; }

# 1. lease (conditional write in R2, epoch+1)
lease=$(HUBPY take $FORCE) || die "lease held by another hub and not expired"
epoch=$(echo "$lease" | python3 -c 'import json,sys;print(json.load(sys.stdin)["epoch"])')
echo "lease taken, epoch $epoch"

# 2. DB from the last replica path, 3. media, 4. keys + .env
old=$(s3 cp "s3://$R2_BUCKET/db_path" - 2>/dev/null || echo hub)
mkdir -p "$DATA"; chmod 700 "$DATA"
[ -f "$DATA/hub.db" ] && mv "$DATA/hub.db" "$DATA/hub-pre-promote-$(date +%Y%m%d-%H%M%S).db"
R2_PATH="$old" HUB_DB="$DATA/hub.db" "$REPO/deploy/litestream-run.sh" restore -o "$DATA/hub.db" "$DATA/hub.db"
rclone copy r2c: "$DATA/media"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
s3 cp --quiet "s3://$R2_BUCKET/keys.tar.age" "$tmp/k.age"
age -d -i "$IDENT" -o "$tmp/k.tar" "$tmp/k.age"
tar -xf "$tmp/k.tar" -C "$DATA" root_signing.pem secret_drop.key vapid_private.pem
tar -xf "$tmp/k.tar" -C "$REPO/services/hub" .env
chmod 600 "$DATA"/*.pem "$DATA/secret_drop.key" "$REPO/services/hub/.env"
grep -q '^HUB_FAILOVER=' "$REPO/services/hub/.env" || echo 'HUB_FAILOVER=on' >> "$REPO/services/hub/.env"

# 5. code and UI
git -C "$REPO" pull --ff-only
(cd "$REPO/services/hub" && uv sync --extra failover)
if ! s3 cp --quiet "s3://$R2_BUCKET/static.tar.gz" "$tmp/s.tgz"; then
  need npm; (cd "$REPO" && task build)
else
  mkdir -p "$REPO/services/hub/static" && tar -xzf "$tmp/s.tgz" -C "$REPO/services/hub/static"
fi

# 6. hub, 7. litestream to a fresh path for this epoch, replicate job
echo "hub/e$epoch" > "$DATA/.r2_path"
"$FO/service.sh" start
printf 'hub/e%s' "$epoch" | s3 cp - "s3://$R2_BUCKET/db_path"

# 8. stable name: serve this hub as the Tailscale Service
tailscale serve --service="$STABLE_SERVICE" --https=443 --bg http://127.0.0.1:8790
for _ in $(seq 30); do curl -fsS -m 3 http://127.0.0.1:8790/healthz >/dev/null && break; sleep 2; done
command -v hub-send >/dev/null && hub-send t4 "Hub moved to $HOST, epoch $epoch, DB from $old" || true
echo "promoted: $HOST is hub (epoch $epoch)"
