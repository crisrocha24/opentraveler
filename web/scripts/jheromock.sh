#!/usr/bin/env bash
# Regenerate the hero mock data (web/src/mock/hero/) on jeranaias.
# usage: web/scripts/jheromock.sh [part,part,...]
# Streams the repo to jeranaias WSL ~/mfgr-runs/heromock, runs hero_mock.py there
# (real geometry, routing and inspection stages; HLR drawing; thumbnails) and
# copies the results back.
set -euo pipefail
root="$(git rev-parse --show-toplevel)"
cd "$root"
only="${1:-}"
dest="web/src/mock/hero"
mkdir -p "$dest"
remote=$(cat <<'EOF'
set -e
d=~/mfgr-runs/heromock; mkdir -p $d; cd $d
tar -xzf -
export PATH=$HOME/.local/bin:$PATH
uv sync -q --python 3.12 >&2
rm -rf /tmp/heromock-out
uv run python web/scripts/hero_mock.py /tmp/heromock-out $ONLY >&2
tar -czf - -C /tmp/heromock-out --exclude=_step .
EOF
)
b64=$(printf %s "$remote" | base64 -w0)
tmp=$(mktemp -d)
git ls-files -co --exclude-standard -z | grep -zv '^web/src/mock/hero/' | tar --null -T - -czf "$tmp/in.tgz"
# jeranaias drops connections under load: retry with backoff
for i in 1 2 3 4 5 6 7 8; do
  if ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes -o ConnectTimeout=20 Jesse@jeranaias       "wsl -d Ubuntu-22.04 -- env ONLY=$only B64=$b64 bash -lc 'eval \"\$(echo \$B64 | base64 -d)\"'"       < "$tmp/in.tgz" > "$tmp/out.tgz" 2> >(grep -av -i "post-quantum\|store now\|server may need" >&2)       && [ -s "$tmp/out.tgz" ]; then break; fi
  echo "attempt $i failed; retrying" >&2; sleep $((i * 40))
done
tar -xzf "$tmp/out.tgz" -C "$dest"
rm -rf "$tmp"
ls -la "$dest"
