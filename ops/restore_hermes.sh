#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

BASE="${RELAY_BASE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
SYSCTL="${SYSTEMCTL_BIN:-systemctl}"
LOG="$BASE/data/rollback.log"
mkdir -p "$BASE/data"
chmod 700 "$BASE/data"

ts="$(date -Iseconds)"
echo "[$ts] restore_hermes triggered reason=${1:-on_failure}" >> "$LOG"

"$SYSCTL" --user stop taemong-relay.service || exit 1
state=$("$SYSCTL" --user show -p ActiveState --value taemong-relay.service) || exit 1
[[ "$state" == inactive || "$state" == failed ]] || exit 1
"$SYSCTL" --user reset-failed taemong-relay.service 2>/dev/null || true
"$SYSCTL" --user start hermes-gateway.service

if "$SYSCTL" --user is-active --quiet hermes-gateway.service; then
  echo "[$(date -Iseconds)] hermes-gateway.service active (restored)" >> "$LOG"
  exit 0
fi

echo "[$(date -Iseconds)] ERROR: hermes-gateway.service failed to start" >> "$LOG" >&2
exit 1
