#!/usr/bin/env bash
# Run the test suite on jeranaias (never on the laptop).
# usage: scripts/jtest.sh <run-name> [pytest args...]
# Streams the working tree (tracked + untracked, minus .gitignore) to
# jeranaias WSL ~/mfgr-runs/<run-name>/ and runs `uv run pytest` there.
set -euo pipefail
name="${1:?run name}"; shift || true
root="$(git rev-parse --show-toplevel)"
cd "$root"
args="$*"
git ls-files -co --exclude-standard -z | tar --null -T - -czf - \
  | ssh -i ~/.ssh/id_ed25519_jeranaias -o BatchMode=yes Jesse@jeranaias \
    "wsl -d Ubuntu-22.04 -- bash -lc 'set -e; d=~/mfgr-runs/$name; mkdir -p \$d; cd \$d; tar -xzf -; export PATH=\$HOME/.local/bin:\$PATH; uv sync -q --python 3.12; uv run pytest -q $args'" \
  2>&1 | grep -av -i "post-quantum\|store now\|server may need"
