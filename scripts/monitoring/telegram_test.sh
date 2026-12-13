#!/usr/bin/env bash
# Check the Telegram bot before wiring it into Alertmanager.
#   scripts/monitoring/telegram_test.sh <chat_id>         # sends a test message
#   scripts/monitoring/telegram_test.sh                   # prints recent updates to find the chat id
# The token is read from monitoring/secrets/telegram_bot_token (never passed on the command line).
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"
TOKEN_FILE=monitoring/secrets/telegram_bot_token
[ -s "$TOKEN_FILE" ] || { echo "Run scripts/monitoring/prepare-secrets.sh first"; exit 1; }
TOKEN=$(cat "$TOKEN_FILE")
API="https://api.telegram.org/bot${TOKEN}"

if [ $# -eq 0 ]; then
  echo "Send any message in the group that contains the bot, then look for \"chat\":{\"id\": ... } below:"
  curl -fsS "$API/getUpdates" | python3 -c 'import json,sys
for u in json.load(sys.stdin).get("result", []):
    m = u.get("message") or u.get("channel_post") or u.get("my_chat_member") or {}
    c = m.get("chat", {})
    if c: print(c.get("id"), c.get("type"), c.get("title") or c.get("username"))'
  exit 0
fi

curl -fsS -o /dev/null -X POST "$API/sendMessage" \
  --data-urlencode "chat_id=$1" \
  --data-urlencode "parse_mode=HTML" \
  --data-urlencode "text=✅ <b>TechMarket monitoring</b>: test message, the bot works."
echo "Sent. Put chat_id: $1 into monitoring/alertmanager/alertmanager.yml"
