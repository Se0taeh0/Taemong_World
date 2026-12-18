#!/usr/bin/env bash
# One-line installer for Ubuntu / WSL Ubuntu:
#   curl -fsSL https://raw.githubusercontent.com/Se0taeh0/Taemong_World/main/install.sh | bash
# Installs base packages, downloads Taemong World, then opens the setup wizard
# (a window when a desktop is available, otherwise the terminal wizard).
set -euo pipefail

REPO="${TAEMONG_REPO:-https://github.com/Se0taeh0/Taemong_World.git}"
DIR="${TAEMONG_DIR:-$HOME/Taemong_World}"

echo "=== Taemong World 설치 ==="

if ! command -v apt-get >/dev/null 2>&1; then
  echo "Ubuntu(또는 WSL Ubuntu)에서 실행해 줘." >&2
  exit 1
fi

need=()
for pkg in git curl ca-certificates xz-utils python3 python3-venv python3-tk; do
  dpkg -s "$pkg" >/dev/null 2>&1 || need+=("$pkg")
done
if [ "${#need[@]}" -gt 0 ]; then
  echo "기본 패키지 설치: ${need[*]} (sudo 비밀번호를 물어볼 수 있어)"
  sudo apt-get update -y
  sudo apt-get install -y "${need[@]}"
fi

if [ -d "$DIR/.git" ]; then
  echo "기존 폴더 업데이트: $DIR"
  git -C "$DIR" pull --ff-only
else
  echo "내려받는 중: $DIR"
  git clone --depth 1 "$REPO" "$DIR"
fi

case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) export PATH="$HOME/.local/bin:$PATH"
     grep -qs 'HOME/.local/bin' "$HOME/.bashrc" || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc" ;;
esac

cd "$DIR"
mode=""
if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && python3 -c "import tkinter; tkinter.Tk().destroy()" >/dev/null 2>&1; then
  mode="gui"
  echo "설정 창을 열게. 로그인이 필요하면 이 터미널에 안내가 나와."
else
  echo "화면을 찾지 못해서 터미널에서 설정할게."
fi
# curl | bash leaves stdin on the pipe; give the wizard the real terminal.
if [ -r /dev/tty ]; then
  exec python3 setup_wizard/wizard.py $mode </dev/tty
fi
exec python3 setup_wizard/wizard.py $mode
