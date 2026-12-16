#!/usr/bin/env bash
# Run the local operator CLI from any working directory.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
python="${PYTHON:-python3}"
if [[ -z "${PYTHON:-}" && -x .venv/bin/python ]]; then
    python=.venv/bin/python
fi
exec "$python" -m scripts.manage_seed "$@"
