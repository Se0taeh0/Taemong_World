#!/usr/bin/env bash
set -euo pipefail

export XDG_RUNTIME_DIR="/run/user/$(id -u)"
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
export DISPLAY="${DISPLAY:-:1}"

dbus-update-activation-environment --systemd DISPLAY="$DISPLAY"
if ! systemctl --user is-active --quiet gnome-keyring-daemon.service; then
  systemctl --user start gnome-keyring-daemon.socket gnome-keyring-daemon.service
fi

echo "[1/3] 기본 키링 생성/확인 중 (VNC :1 화면에 비밀번호 창이 뜨면 빈칸으로 확인을 눌러주세요)..."
/usr/bin/python3 -I -B -c "
import dbus, dbus.mainloop.glib
from gi.repository import GLib
dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
svc_obj = bus.get_object('org.freedesktop.secrets', '/org/freedesktop/secrets')
svc = dbus.Interface(svc_obj, 'org.freedesktop.Secret.Service')
default_col = str(svc.ReadAlias('default'))
if default_col == '/':
    props = {'org.freedesktop.Secret.Collection.Label': dbus.String('login')}
    col, prompt_path = svc.CreateCollection(props, dbus.String('default'))
    if str(prompt_path) != '/':
        loop = GLib.MainLoop()
        state = {'done': False, 'dismissed': False}
        p_obj = bus.get_object('org.freedesktop.secrets', prompt_path)
        def on_done(dismissed, result):
            state['done'] = True
            state['dismissed'] = bool(dismissed)
            loop.quit()
        p_obj.connect_to_signal('Completed', on_done, dbus_interface='org.freedesktop.Secret.Prompt')
        GLib.timeout_add_seconds(120, loop.quit)
        dbus.Interface(p_obj, 'org.freedesktop.Secret.Prompt').Prompt('')
        loop.run()
        if not state['done'] or state['dismissed']:
            raise SystemExit('키링 생성 창이 취소되었거나 VNC(:1)에서 120초 내 응답이 없었습니다.')
print('default_keyring:', str(svc.ReadAlias('default')))
"

echo "[2/3] 아래 Google 로그인 링크를 브라우저에서 열고, 나온 인증 코드를 여기에 붙여넣어 주세요:"
AGY_BIN="${AGY_BIN:-$(command -v agy || echo "$HOME/.local/bin/agy")}"
env -u SSH_CLIENT -u SSH_CONNECTION -u SSH_TTY "$AGY_BIN" login --no-browser

echo "[3/3] 백그라운드 서비스 인증 확인 중..."
systemd-run --user --wait --pipe --collect "$AGY_BIN" login --status
