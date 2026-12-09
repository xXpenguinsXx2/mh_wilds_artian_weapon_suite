#!/usr/bin/env bash
# Linux equivalent of run_skill_reroller.bat: launches the Skill Reroller GUI.
set -euo pipefail

cd "$(dirname "$0")/.."

export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv not found. Run scripts/setup_linux.sh first." >&2
    exit 1
fi

echo "Starting GUI..."
uv run main.py "$@"
echo "GUI closed."
