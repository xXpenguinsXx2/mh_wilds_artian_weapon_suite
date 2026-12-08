#!/usr/bin/env bash
# Sets up the project on Linux: installs uv (if missing), then creates the
# .venv with the pinned Python version and all locked dependencies.
set -euo pipefail

cd "$(dirname "$0")/.."

# uv installs to ~/.local/bin by default; make sure it is on PATH for this run.
export PATH="$HOME/.local/bin:$PATH"

if ! command -v uv >/dev/null 2>&1; then
    echo "uv not found. Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

echo "Creating .venv and installing dependencies (this may take a while)..."
uv sync

echo
echo "Setup complete. Start the GUI with: scripts/run_skill_reroller.sh"
