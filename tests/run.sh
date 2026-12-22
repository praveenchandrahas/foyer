#!/usr/bin/env bash
# Runs every test (python3 only; no network, no library needed). Used by the SDHT umbrella's scripts/test-all.sh.
set -eo pipefail
cd "$(dirname "$0")/.."
python3 -W error::ResourceWarning -m unittest discover -s tests -p 'test_*.py' -v 2>&1 | tail -n "${TAIL:-8}"
