#!/usr/bin/env bash
# Run the Carbon-facing test files (detach with bg.sh so a dropped ssh session can't kill it):
#   bash testbench/carbon/bg.sh tests testbench/carbon/run_tests.sh [extra pytest args]
# The last line of the log is "RC=<pytest exit code>".
cd "$(dirname "$0")/../.."
uv run pytest -q -s -p no:cacheprovider -rfE \
  tests/test_carbon_db_release.py tests/test_carbon_http_release.py tests/test_carbon_http_resume.py \
  tests/test_carbon_http_gen.py tests/test_api_flow.py tests/test_mcp_server.py "$@"
echo "RC=$?"
