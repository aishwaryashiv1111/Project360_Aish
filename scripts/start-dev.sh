#!/usr/bin/env bash
# Starts the API (port 8000) and the UI (port 5173) in the background. Logs go to /tmp/p360-*.log
set -uo pipefail
cd "$(dirname "$0")/.."
# If live Zoho secrets are present (Codespaces secrets), switch to live mode automatically.
if [[ -n "${ZOHO_CLIENT_ID:-}" && -n "${ZOHO_CLIENT_SECRET:-}" && -n "${ZOHO_REFRESH_TOKEN:-}" && "${ZOHO_MODE:-mock}" == "mock" && "${ZOHO_FORCE_MOCK:-}" != "1" ]]; then
  export ZOHO_MODE=live
fi
if [[ -n "${EXOTEL_API_KEY:-}" && -n "${EXOTEL_API_TOKEN:-}" && -n "${EXOTEL_SID:-}" && "${TELEPHONY_MODE:-mock}" == "mock" && "${TELEPHONY_FORCE_MOCK:-}" != "1" ]]; then
  export TELEPHONY_MODE=live
fi
if [[ -n "${WHATSAPP_TOKEN:-}" && -n "${WHATSAPP_PHONE_NUMBER_ID:-}" && "${WHATSAPP_MODE:-mock}" == "mock" && "${WHATSAPP_FORCE_MOCK:-}" != "1" ]]; then
  export WHATSAPP_MODE=live
fi
if [[ -n "${ZOHO_BOOKS_ORG_ID:-}${XERO_CLIENT_ID:-}" && "${ACCOUNTING_MODE:-mock}" == "mock" && "${ACCOUNTING_FORCE_MOCK:-}" != "1" ]]; then
  export ACCOUNTING_MODE=live
fi
if [[ -n "${ZOHO_CLIENT_ID:-}" && "${CRM_SOURCE:-zoho_crm}" == "zoho_crm" && "${ZOHO_CRM_MODE:-mock}" == "mock" ]]; then
  export ZOHO_CRM_MODE=live
fi
# Demo users' password: DEMO_PASSWORD if set, otherwise one generated once and kept in .demo-password (git-ignored)
if [[ -z "${DEMO_PASSWORD:-}" ]]; then
  [[ -s .demo-password ]] || python3 -c 'import secrets; print(secrets.token_urlsafe(12))' > .demo-password
  DEMO_PASSWORD="$(cat .demo-password)"
fi
export DEMO_PASSWORD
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
# setsid detaches the servers so they keep running after the Codespaces start-up step ends
(cd backend && setsid nohup python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload > /tmp/p360-api.log 2>&1 < /dev/null &)
(cd frontend && [ -d node_modules ] || npm install --no-audit --no-fund > /tmp/p360-npm.log 2>&1)
(cd frontend && setsid nohup npm run dev > /tmp/p360-ui.log 2>&1 < /dev/null &)
sleep 6
if ! curl -s -o /dev/null http://localhost:5173/; then echo "UI dev server did not start; last log lines:"; tail -20 /tmp/p360-ui.log; fi
echo "Project 360 is starting (CRM: ${CRM_SOURCE:-zoho_crm}/${ZOHO_CRM_MODE:-mock} · accounting: ${ACCOUNTING_MODE:-mock} · Zoho: ${ZOHO_MODE:-mock} · calls: ${TELEPHONY_MODE:-mock} · WhatsApp: ${WHATSAPP_MODE:-mock})"
echo "  UI : port 5173   (open the forwarded address from the PORTS tab)"
echo "       or port 8000, which serves the built UI and the API together"
echo "  API: port 8000   /api/docs"
echo "  Logs: tail -f /tmp/p360-api.log /tmp/p360-ui.log"
echo "  Sign in: cfo@sandhata.com with the password in .demo-password, or your DEMO_PASSWORD (other demo users on the login page)"
