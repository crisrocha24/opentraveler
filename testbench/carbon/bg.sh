#!/usr/bin/env bash
# Start a command detached (survives the ssh session), logging to ~/mfgr-runs/carbon-up/<name>.log.
#   bash testbench/carbon/bg.sh <log-name> <script> [args...]
set -eu
name="$1"; shift
log="$HOME/mfgr-runs/carbon-up/$name.log"
mkdir -p "$(dirname "$log")"
nohup setsid bash "$@" > "$log" 2>&1 < /dev/null &
echo "started pid $! -> $log"
