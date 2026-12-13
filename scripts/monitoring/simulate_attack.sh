#!/usr/bin/env bash
# Generate attack traffic against YOUR OWN local stack to demonstrate that monitoring
# detects it and Telegram receives the alerts. Never run it against anything else.
#   scripts/monitoring/simulate_attack.sh [http://localhost:8084]
# Expected alerts within ~1-2 minutes: BruteForceLogin, RateLimitTriggered, AdminPanelProbe,
# and WafRuleMatches (WAF_MODE=DetectionOnly) or WafBlockingAttacker (WAF_MODE=On).
set -uo pipefail
TARGET="${1:-http://localhost:8084}"
case "$TARGET" in
  http://localhost*|http://127.0.0.1*) ;;
  *) echo "Refusing: only localhost targets are allowed"; exit 1 ;;
esac
code() { curl -s -o /dev/null -w '%{http_code}' -H 'Accept: text/html' "$@"; }

echo "1) Brute force: 12 wrong passwords on /api/auth/login/"
for i in $(seq 1 12); do
  printf '%s ' "$(code -X POST -H 'Content-Type: application/json' \
    -d "{\"username\":\"victim\",\"password\":\"wrong-$i\"}" "$TARGET/api/auth/login/")"
done; echo

echo "2) Admin panel probing: 6 anonymous requests to /admin/"
for p in / /login/ /auth/user/ /shop/order/ /auth/group/ /logout/; do
  printf '%s ' "$(code "$TARGET/admin$p")"
done; echo

echo "3) Injection payloads (the WAF should match them): 25 requests"
payloads=(
  "q=%3Cscript%3Ealert(1)%3C%2Fscript%3E"
  "id=1%27%20OR%20%271%27%3D%271"
  "file=..%2F..%2F..%2Fetc%2Fpasswd"
  "cmd=%3Bcat%20%2Fetc%2Fpasswd"
  "url=http%3A%2F%2F169.254.169.254%2Flatest%2Fmeta-data%2F"
)
for _ in 1 2 3 4 5; do
  for p in "${payloads[@]}"; do printf '%s ' "$(code "$TARGET/?$p")"; done
done; echo

echo "Done. Watch Telegram, Grafana (http://localhost:3000) and http://localhost:9093 (Alertmanager)."
