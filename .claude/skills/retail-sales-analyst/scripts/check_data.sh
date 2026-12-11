#!/usr/bin/env bash
# Run the project's data checks and print one line per check.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../../.." && pwd)"
exec "$root/.venv/bin/python" -m retail.checks
