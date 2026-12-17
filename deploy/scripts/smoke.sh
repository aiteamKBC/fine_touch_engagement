#!/usr/bin/env bash
# Post-start smoke test from any machine. Usage: bash deploy/scripts/smoke.sh https://CHANGE_ME.example.com
set -euo pipefail
BASE=${1:?public https origin}
HOST=${BASE#https://}

echo "== health (expect 200 {\"status\":\"ok\"}: database and Redis reachable)"
curl -fsS "$BASE/api/v1/health/"; echo

echo "== SPA (expect 200 and HSTS)"
curl -fsSI "$BASE/" | grep -Ei "^HTTP|strict-transport"

echo "== HTTP redirects to HTTPS (expect 301)"
curl -sSI "http://$HOST/" | head -1

echo "== API requires sign-in (expect 403)"
curl -s -o /dev/null -w "%{http_code}\n" "$BASE/api/v1/agent/workspace/"

echo "== provider event endpoint closed (expect 404)"
curl -s -o /dev/null -w "%{http_code}\n" -X POST "$BASE/api/v1/telephony/providers/none/events/"

echo "== WebSocket upgrade (expect 101 Switching Protocols)"
curl -sS -i -N --max-time 3 --http1.1 \
  -H "Connection: Upgrade" -H "Upgrade: websocket" -H "Sec-WebSocket-Version: 13" \
  -H "Sec-WebSocket-Key: ZnRlYy1zbW9rZS10ZXN0MQ==" -H "Origin: $BASE" \
  "$BASE/ws/health/" | head -1 || true
