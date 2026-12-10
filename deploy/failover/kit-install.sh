#!/usr/bin/env bash
# One-time per promotable node (task hub:kit-install): R2 creds and the media crypt password from
# 1Password (op://assistant/agent-hub-promote/<NAME>) into the Keychain (macOS, service
# agent-hub-promote) or ~/.config/agent-hub/promote.env (Linux, mode 600), and an age identity at
# ~/.config/agent-hub/age.key. Prints only the age PUBLIC key: add it to recipients.txt, commit,
# and the hub re-encrypts the bundle on its next replicate run. Never prints a secret.
. "$(dirname "$0")/lib.sh"
promotable || die "$HOST may not become hub (FAILOVER_DENY/FAILOVER_ALLOW)"
need op age-keygen
dir="$HOME/.config/agent-hub"; mkdir -p "$dir"; chmod 700 "$dir"
for k in R2_ACCOUNT_ID R2_ACCESS_KEY_ID R2_SECRET_ACCESS_KEY R2_BUCKET MEDIA_CRYPT_PASS; do
  v=$(op read "op://assistant/agent-hub-promote/$k") || die "1Password: $k missing"
  if [ "$(uname)" = Darwin ]; then
    security add-generic-password -U -s agent-hub-promote -a "$k" -w "$v"
  else
    f="$dir/promote.env"; touch "$f"; chmod 600 "$f"
    grep -v "^$k=" "$f" > "$f.tmp" || true; printf '%s=%q\n' "$k" "$v" >> "$f.tmp"; mv "$f.tmp" "$f"; chmod 600 "$f"
  fi
done
[ -f "$dir/age.key" ] || { age-keygen -o "$dir/age.key" 2>/dev/null; chmod 600 "$dir/age.key"; }
echo "kit installed on $HOST. Add this line to deploy/failover/recipients.txt:"
echo "$(age-keygen -y "$dir/age.key")  # $HOST"
