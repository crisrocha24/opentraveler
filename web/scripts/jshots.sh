#!/usr/bin/env bash
# Headless screenshots of the mock preview on jeranaias (run jbuild.sh serve first).
# usage: web/scripts/jshots.sh <local-out-dir>
# Installs Playwright + Chromium in jeranaias WSL ~/mfgr-web-shots (outside the
# repo), runs scripts/shots.mjs against http://127.0.0.1:5180 and copies the
# PNGs back as a tarball.
set -euo pipefail
out="${1:?local output dir}"
mkdir -p "$out"
remote=$(cat <<'EOF'
set -e
. ~/.nvm/nvm.sh >/dev/null; nvm use 22 >/dev/null
mkdir -p ~/mfgr-web-shots/out && cd ~/mfgr-web-shots
[ -f package.json ] || npm init -y >/dev/null
npm ls playwright >/dev/null 2>&1 || npm i -s playwright@1.49.1 --no-audit --no-fund >&2
npx playwright install chromium >&2 2>&1
echo "$SHOTS" | base64 -d | gunzip > shots.mjs
rm -f out/*.png
timeout 150 node shots.mjs http://127.0.0.1:5180 out >&2 || echo "shots.mjs failed" >&2
tar -czf - -C out .
EOF
)
b64=$(printf %s "$remote" | base64 -w0)
shots=$(gzip -9c < "$(dirname "$0")/shots.mjs" | base64 -w0)
tgz=$(mktemp)
trap 'rm -f "$tgz"' EXIT
# jeranaias drops connections under load: retry with backoff
for i in 1 2 3 4 5 6; do
  ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes -o ConnectTimeout=20 Jesse@jeranaias \
    "wsl -d Ubuntu-22.04 -- env B64=$b64 SHOTS=$shots bash -lc 'eval \"\$(echo \$B64 | base64 -d)\"'" \
    > "$tgz" 2> >(grep -v -i "post-quantum\|store now\|server may need" >&2) || true
  [ -s "$tgz" ] && break
  echo "connection attempt $i failed; retrying" >&2
  sleep $((i * 45))
done
tar -xzf "$tgz" -C "$out"
ls "$out"
