#!/usr/bin/env bash
# One-time setup (runs automatically when the Codespace is created).
set -euo pipefail
cd "$(dirname "$0")/.."
python -m pip install --upgrade pip -q
pip install -q -r backend/requirements.txt -r backend/requirements-dev.txt
(cd frontend && (npm ci --ignore-scripts --no-audit --no-fund || npm install --ignore-scripts --no-audit --no-fund) && npm run build)
echo "Setup complete. Start with: bash scripts/start-dev.sh"
