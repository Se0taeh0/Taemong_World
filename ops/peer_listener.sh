#!/bin/bash
# Run status without reading configuration, session credentials or chat history.
set -euo pipefail
cd "$(dirname "$0")/.."
unit=taemong-telethon.service
render() { sed -e "s|__WORKDIR__|$PWD|g" -e "s|__USER__|$(stat -c %U .)|g" "ops/$unit.example" > "$1"; }
case "${1:-status}" in
  status)
    .venv/bin/python3 -I -B -c 'import telethon, qrcode; print("Telethon",telethon.__version__)'
    systemctl show "$unit" -p Id -p LoadState -p ActiveState -p UnitFileState
    export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
    export DBUS_SESSION_BUS_ADDRESS="${DBUS_SESSION_BUS_ADDRESS:-unix:path=$XDG_RUNTIME_DIR/bus}"
    systemctl --user show taemong-relay.service -p Id -p LoadState -p ActiveState -p UnitFileState
    ;;
  verify)
    dir=$(mktemp -d)
    trap 'rm -f "$dir/$unit"; rmdir "$dir"' EXIT
    render "$dir/$unit"
    systemd-analyze verify "$dir/$unit"
    .venv/bin/python3 -B -m unittest test_telethon_listener
    ;;
  install)
    if [[ $(systemctl show "$unit" -p LoadState --value) != not-found ]]; then
      echo "Existing service retained"
      exit 0
    fi
    bash ops/peer_listener.sh verify
    render "/etc/systemd/system/$unit"
    chmod 0644 "/etc/systemd/system/$unit"
    systemctl daemon-reload
    systemctl enable "$unit"
    ;;
  *) echo "Usage: $0 status|verify|install" >&2; exit 2 ;;
esac
