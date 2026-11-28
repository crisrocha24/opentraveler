#!/usr/bin/env bash
# Wipe this project's volumes and bring the instance up again from scratch
# (needed when the Carbon pin moves: the database must match the app version).
#   bash testbench/carbon/rebuild.sh [db|full]
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
bash "$HERE/down.sh" --wipe
bash "$HERE/up.sh" "${1:-full}"
