#!/usr/bin/env bash
# From the laptop: copy the working tree to jeranaias WSL ~/mfgr-runs/carbon-up and run
# one command there (one ssh connection; retried on the flaky sshd handshake).
#   bash testbench/carbon/push.sh "bash testbench/carbon/bg.sh up testbench/carbon/up.sh full"
# The remote command must avoid cmd.exe specials (| & > < ^) since it passes through cmd.
set -u
cmd="${1:-bash testbench/carbon/status.sh}"
root="$(git rev-parse --show-toplevel)"
for _ in 1 2 3 4 5 6; do
  out=$(cd "$root" && git ls-files -co --exclude-standard -z | tar --null -T - -czf - 2>/dev/null \
    | timeout "${PUSH_TIMEOUT:-600}" ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes -o ConnectTimeout=20 \
      Jesse@jeranaias "wsl -d Ubuntu-22.04 -- bash -lc 'set -e; d=~/mfgr-runs/carbon-up; mkdir -p \$d; cd \$d; tar -xzf -; echo PUSHED; $cmd'" 2>&1 \
    | tr -d '\0' | grep -av -i "post-quantum\|store now\|server may need")
  if printf '%s' "$out" | grep -q PUSHED; then printf '%s\n' "$out"; exit 0; fi
done
printf '%s\n' "$out"; echo "PUSH-FAILED" >&2; exit 1
