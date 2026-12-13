#!/usr/bin/env bash
# Decrypt monitoring secrets from secrets/monitoring.enc.env (SOPS + age) into
# monitoring/secrets/*, which docker compose mounts as Docker secrets.
# The plaintext files are git-ignored and readable only on this machine.
#
# First time (creates the encrypted file, opens your editor):
#   sops edit secrets/monitoring.enc.env
#     TELEGRAM_BOT_TOKEN=123456:ABC...
#     GRAFANA_ADMIN_PASSWORD=<long random string>
set -euo pipefail
cd "$(git rev-parse --show-toplevel)"

SRC=secrets/monitoring.enc.env
DIR=monitoring/secrets

command -v sops >/dev/null || { echo "sops not found (see docs/SECRETS.md)"; exit 1; }
[ -f "$SRC" ] || { echo "$SRC not found. Create it with: sops edit $SRC"; exit 1; }

umask 077
mkdir -p "$DIR"
chmod 700 "$DIR"
# exec-env puts the decrypted values only into the environment of this one command
# shellcheck disable=SC2016  # expanded by the shell that sops starts, on purpose
sops exec-env "$SRC" '
  printf %s "$TELEGRAM_BOT_TOKEN"     > monitoring/secrets/telegram_bot_token
  printf %s "$GRAFANA_ADMIN_PASSWORD" > monitoring/secrets/grafana_admin_password
'
for f in telegram_bot_token grafana_admin_password; do
  [ -s "$DIR/$f" ] || { echo "ERROR: $f is empty - add it to $SRC"; exit 1; }
done
# Alertmanager runs as "nobody" and Grafana as "grafana": they must be able to read the
# files. The directory itself stays 700, so other users on the host cannot list it.
chmod 644 "$DIR"/telegram_bot_token "$DIR"/grafana_admin_password
echo "OK: $DIR/telegram_bot_token, $DIR/grafana_admin_password"
