#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

UNIT="${1:-taemong-hermes-rollback}"
systemctl --user stop "${UNIT}.timer" 2>/dev/null || true
systemctl --user reset-failed "${UNIT}.timer" "${UNIT}.service" 2>/dev/null || true
echo "disarmed=${UNIT}.timer"
