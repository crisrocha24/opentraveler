#!/usr/bin/env bash
# Wipe this project's volumes and bring the instance up again from scratch
# (needed when the Carbon pin moves: the database must match the app version).
#   bash testbench/carbon/rebuild.sh [db|full]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
bash "$HERE/down.sh" --wipe
# Drop this project's images built for an older pin (only mfgr-carbon/* tags) to free disk.
keep="${CARBON_REF:-78c72afe133b845521ba83bb53d4e9156b65cd53}"; keep="${keep:0:9}"
for img in $(docker image ls --format '{{.Repository}}:{{.Tag}}' | grep -E '^mfgr-carbon/(erp|bootstrap):' | grep -v ":$keep\$" || true); do
  docker image rm "$img"
done
bash "$HERE/up.sh" "${1:-full}"
