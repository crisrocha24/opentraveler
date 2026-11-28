#!/usr/bin/env bash
# Start a script detached as a transient systemd unit, so it survives the ssh/wsl.exe
# session (WSL kills plain nohup'd children when the session ends).
# Log: ~/mfgr-runs/carbon-up/<name>.log; unit: mfgr-carbon-<name>.
#   bash testbench/carbon/bg.sh <name> <script> [args...]
set -eu
name="$1"; shift
dir="$(pwd)"
log="$HOME/mfgr-runs/carbon-up/$name.log"
mkdir -p "$(dirname "$log")"
: > "$log"
systemctl reset-failed "mfgr-carbon-$name" 2>/dev/null || true
systemd-run --unit="mfgr-carbon-$name" --collect --working-directory="$dir" \
  --setenv=HOME="$HOME" --setenv=PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin" \
  --property=StandardOutput=append:"$log" --property=StandardError=append:"$log" \
  /bin/bash "$@"
echo "started mfgr-carbon-$name -> $log"
