#!/usr/bin/env bash
# Run the given test files only (detach with bg.sh):
#   bash testbench/carbon/bg.sh some testbench/carbon/run_some.sh tests/test_carbon_http_parity.py
# The last line of the log is "RC=<pytest exit code>".
cd "$(dirname "$0")/../.."
uv run pytest -q -s -p no:cacheprovider -rfE "$@"
echo "RC=$?"
