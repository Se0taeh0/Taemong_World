#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"

BASE="${RELAY_BASE:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
SECS="${1:-300}"
UNIT="${2:-taemong-hermes-rollback}"
CMD="${3:-$BASE/ops/restore_hermes.sh}"
ARG="${4:-5min_auto_rollback}"

systemctl --user stop "${UNIT}.timer" 2>/dev/null || true
systemctl --user reset-failed "${UNIT}.timer" "${UNIT}.service" 2>/dev/null || true

systemd-run --user \
  --unit="$UNIT" \
  --description="Auto-restore Hermes Gateway after ${SECS}s if unapproved" \
  --on-active="${SECS}s" \
  --timer-property=AccuracySec=1s \
  "$CMD" "$ARG"

systemctl --user list-timers "${UNIT}.timer" --all --no-pager
