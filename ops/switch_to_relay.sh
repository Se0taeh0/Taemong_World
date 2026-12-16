#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

BASE="${RELAY_BASE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
UNIT_DIR="${SYSTEMD_USER_DIR:-$HOME/.config/systemd/user}"
ENV_FILE="${RELAY_ENV_FILE:-$BASE/data/relay.env}"
SYSCTL="${SYSTEMCTL_BIN:-systemctl}"
WAIT_SECS="${RELAY_HEALTH_WAIT_SECS:-12}"

if [ ! -f "$ENV_FILE" ]; then
  echo "Missing $ENV_FILE (copy data/relay.env.example -> data/relay.env with chmod 600)" >&2
  exit 1
fi
if [ $(( 8#$(stat -c '%a' "$ENV_FILE") & 8#077 )) -ne 0 ]; then
  echo "Unsafe permissions on $ENV_FILE (require 600)" >&2
  exit 1
fi
if grep -q 'REPLACE_WITH_BOT_TOKEN' "$ENV_FILE"; then
  echo "Bot token placeholder still present in $ENV_FILE" >&2
  exit 1
fi

set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a

"$BASE/.venv/bin/python3" -I -B "$BASE/relay.py" --check

mkdir -p "$UNIT_DIR"
cp "$BASE/ops/taemong-relay.service" "$UNIT_DIR/taemong-relay.service"
cp "$BASE/ops/taemong-hermes-restore.service" "$UNIT_DIR/taemong-hermes-restore.service"

"$SYSCTL" --user daemon-reload
"$SYSCTL" --user stop hermes-gateway.service || exit 1
state=$("$SYSCTL" --user show -p ActiveState --value hermes-gateway.service) || exit 1
[[ "$state" == inactive || "$state" == failed ]] || exit 1

if ! "$SYSCTL" --user start taemong-relay.service; then
  "$BASE/ops/restore_hermes.sh" "start_failed"
  exit 1
fi

elapsed=0
while [ "$elapsed" -lt "$WAIT_SECS" ]; do
  if ! "$SYSCTL" --user is-active --quiet taemong-relay.service; then
    "$BASE/ops/restore_hermes.sh" "healthcheck_inactive"
    exit 1
  fi
  sleep 1
  elapsed=$((elapsed + 1))
done

echo "taemong-relay.service healthy for ${WAIT_SECS}s"
