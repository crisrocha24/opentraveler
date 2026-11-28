#!/usr/bin/env bash
# Fallback for scripts/jtest.sh when jeranaias WSL will not start: runs the
# suite natively on jeranaias Windows with uv. Still never on the laptop.
# usage (from the repo root): bash testbench/carbon_mock/wtest.sh <run-name> [pytest args...]
set -uo pipefail
name="${1:?run name}"; shift || true
args="$*"
d="C:\\Users\\Jesse\\mfgr-runs-win\\$name"
ssh_j() { ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes -o ConnectTimeout=20 -o ServerAliveInterval=30 \
          Jesse@jeranaias "$@"; }
uploaded=0
for _ in 1 2 3 4 5 6 7 8 9 10; do
  if git ls-files -co --exclude-standard -z | tar --null -T - -czf - \
     | ssh_j "(if not exist $d mkdir $d) & cd /d $d && tar -xzf - && echo UPLOADED" 2>/dev/null | grep -aq UPLOADED; then
    uploaded=1; break
  fi
  sleep 10
done
if [ "$uploaded" != 1 ]; then echo "UPLOAD-FAILED: tree not copied to jeranaias" >&2; exit 2; fi
for _ in 1 2 3 4 5 6; do
  out=$(ssh_j "cd /d $d && set \"PYTHONUTF8=1\" && uv sync -q --python 3.12 2>&1 && uv run pytest -q -p no:cacheprovider $args 2>&1" \
        2>&1 | tr -d '\0' | grep -av -i "post-quantum\|store now\|server may need")
  if printf '%s' "$out" | grep -aq "^Connection closed by\|kex_exchange\|banner exchange" \
     && [ "$(printf '%s\n' "$out" | wc -l)" -le 2 ]; then
    sleep 10; continue
  fi
  break
done
printf '%s\n' "$out"
