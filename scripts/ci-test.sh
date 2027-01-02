#!/usr/bin/env bash
# The repository's full test suite, the same command in CI and on your machine. Needs only python3 (3.10 or newer).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
bash tests/run.sh
