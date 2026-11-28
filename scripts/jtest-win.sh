#!/usr/bin/env bash
# Fallback test runner: native Windows Python on jeranaias (use when WSL is down).
# usage: scripts/jtest-win.sh <run-name> [pytest args...]
set -uo pipefail
name="${1:?run name}"; shift || true
root="$(git rev-parse --show-toplevel)"; cd "$root"
mkdir -p out; raw="out/$name.raw"
for i in 1 2 3 4 5 6 7 8; do
  git ls-files -co --exclude-standard -z | tar --null -T - -czf - \
    | timeout 900 ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes Jesse@jeranaias \
      "mkdir C:\\Users\\Jesse\\mfgr-runs-win\\$name 2>nul & cd /d C:\\Users\\Jesse\\mfgr-runs-win\\$name && tar -xzf - && uv sync -q --python 3.12 && uv run pytest -q -p no:cacheprovider $*" >"$raw" 2>&1
  rc=$?
  tr -cd '\11\12\15\40-\176' <"$raw" | grep -av "post-quantum\|store now\|server may need" >"out/$name.txt"
  if [ -s "out/$name.txt" ] && ! grep -q "kex_exchange\|Connection closed by\|Connection reset\|MaxStartups" "out/$name.txt"; then break; fi
  sleep $((10 + RANDOM % 20))
done
tail -150 "out/$name.txt"; exit $rc
