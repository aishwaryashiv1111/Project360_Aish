#!/usr/bin/env bash
# Starts the API (port 8000) and the UI (port 5173) in the background. Logs go to /tmp/p360-*.log
set -uo pipefail
cd "$(dirname "$0")/.."
# If live Zoho secrets are present (Codespaces secrets), switch to live mode automatically.
if [[ -n "${ZOHO_CLIENT_ID:-}" && -n "${ZOHO_CLIENT_SECRET:-}" && -n "${ZOHO_REFRESH_TOKEN:-}" && "${ZOHO_MODE:-mock}" == "mock" && "${ZOHO_FORCE_MOCK:-}" != "1" ]]; then
  export ZOHO_MODE=live
fi
pkill -f "uvicorn app.main:app" 2>/dev/null || true
pkill -f "vite --host" 2>/dev/null || true
for i in {1..30}; do python - <<'PY' && break || sleep 1
import os, sys
from sqlalchemy import create_engine, text
try:
    create_engine(os.environ.get("DATABASE_URL", "sqlite:///./project360.db")).connect().execute(text("select 1"))
except Exception:
    sys.exit(1)
PY
done
(cd backend && nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload > /tmp/p360-api.log 2>&1 &)
(cd frontend && nohup npm run dev > /tmp/p360-ui.log 2>&1 &)
sleep 3
echo "Project 360 is starting (Zoho mode: ${ZOHO_MODE:-mock})"
echo "  UI : port 5173   (open the forwarded address from the PORTS tab)"
echo "  API: port 8000   /api/docs"
echo "  Logs: tail -f /tmp/p360-api.log /tmp/p360-ui.log"
echo "  Sign in: cfo@sandhata.com / Project360!  (other demo users on the login page)"
