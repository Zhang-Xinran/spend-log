#!/bin/sh
# Start Spend Log. Open the address it prints on your iPhone (same Wi-Fi).
cd "$(dirname "$0")"
[ -d .venv ] || { python3 -m venv .venv && .venv/bin/pip install -q -r server/requirements.txt; }
[ -f .env ] || cp .env.example .env
IP=$(ipconfig getifaddr en0 2>/dev/null || ipconfig getifaddr en1 2>/dev/null)
echo "Spend Log is running."
echo "  On this Mac:    http://localhost:8000"
[ -n "$IP" ] && echo "  On your iPhone: http://$IP:8000"
exec .venv/bin/uvicorn main:app --app-dir server --host 0.0.0.0 --port 8000
