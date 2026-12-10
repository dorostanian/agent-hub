#!/usr/bin/env bash
# Copies what a new hub needs to R2 (the DB itself goes by Litestream). Run on the hub only,
# every 60 s by launchd/systemd (com.agent-hub.replicate). No-op unless HUB_FAILOVER=on.
#   replicate.sh          media changed in the last 2 h (rclone crypt, no deletes) + bundle + UI
#   replicate.sh --full   every media file (nightly)
# Bundle = keys.tar.age: root_signing.pem, secret_drop.key, vapid_private.pem and the hub .env,
# age-encrypted to every key in recipients.txt. Uploaded only when its content changes.
. "$(dirname "$0")/lib.sh"
require_on
need aws rclone age tar shasum
load_kit

if [ "${1:-}" = "--full" ]; then
  rclone copy --fast-list "$DATA/media" r2c:
else
  rclone copy --max-age 2h --no-traverse "$DATA/media" r2c:
fi

grep -q '^age1' "$FO/recipients.txt" || die "no age recipients in recipients.txt"
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
files=(root_signing.pem secret_drop.key vapid_private.pem)
( cd "$DATA" && tar -cf "$tmp/keys.tar" "${files[@]}" -C "$REPO/services/hub" .env )
sum=$(shasum -a 256 "$tmp/keys.tar" | cut -d' ' -f1)
if [ "$sum" != "$(cat "$DATA/.replicated-keys.plain.sha" 2>/dev/null)" ]; then
  # age output differs per run, so compare the plain tar and encrypt only on change
  age -R <(grep '^age1' "$FO/recipients.txt") -o "$tmp/keys.tar.age" "$tmp/keys.tar"
  s3 cp --quiet "$tmp/keys.tar.age" "s3://$R2_BUCKET/keys.tar.age" && echo "$sum" > "$DATA/.replicated-keys.plain.sha"
fi

static="$REPO/services/hub/static"
if [ -f "$static/index.html" ]; then
  tar -czf "$tmp/static.tar.gz" -C "$static" .
  # gzip time stamps vary: hash the file list + contents instead
  ( cd "$static" && find . -type f -exec shasum -a 256 {} + | sort ) > "$tmp/static.sum"
  sum=$(shasum -a 256 "$tmp/static.sum" | cut -d' ' -f1)
  if [ "$sum" != "$(cat "$DATA/.replicated-static.sha" 2>/dev/null)" ]; then
    s3 cp --quiet "$tmp/static.tar.gz" "s3://$R2_BUCKET/static.tar.gz" && echo "$sum" > "$DATA/.replicated-static.sha"
  fi
fi
