#!/usr/bin/env bash
# Detached HTTP hero soak:
#   bash testbench/carbon/bg.sh herohttp testbench/carbon/run_http_hero_soak.sh [--cycles 15]
# The last line of the log is "RC=<exit code>".
cd "$(dirname "$0")/../.."
uv run python testbench/carbon/http_hero_soak.py "$@"
echo "RC=$?"
