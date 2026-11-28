#!/usr/bin/env bash
# Run a command on jeranaias from the laptop, retrying the transient sshd
# refusals ("Connection closed", banner exchange) seen under load.
# usage: testbench/carbon/jssh.sh <timeout-seconds> <windows command line>
#   WSL: testbench/carbon/jssh.sh 120 "wsl -d Ubuntu-22.04 -- bash -lc 'uptime'"
set -u
t="$1"; shift
for _ in 1 2 3 4 5 6; do
  out=$(timeout "$t" ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes -o ConnectTimeout=20 \
        Jesse@jeranaias "$@" 2>&1 | tr -d '\0' | grep -v -i "post-quantum\|store now\|server may need")
  if printf '%s' "$out" | grep -q "Connection closed by\|kex_exchange\|banner exchange\|Connection reset"; then
    continue
  fi
  printf '%s\n' "$out"
  exit 0
done
echo "SSH-FAILED" >&2
exit 1
