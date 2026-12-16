#!/usr/bin/env bash
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BASE"

echo "=== Telegram Agent Relay Setup ==="
echo "Install directory: $BASE"
echo

# 1. Create Python virtualenv
if [ ! -d "$BASE/.venv" ]; then
  echo "[1/5] Creating Python virtual environment (.venv)..."
  python3 -m venv "$BASE/.venv"
else
  echo "[1/5] Using existing virtual environment (.venv)."
fi

read -r -p "Install optional extras (voice STT/TTS, Playwright)? [y/N]: " INSTALL_EXTRAS
if [[ "${INSTALL_EXTRAS:-}" =~ ^[Yy]$ ]]; then
  echo "Installing optional dependencies..."
  "$BASE/.venv/bin/pip" install --upgrade pip
  "$BASE/.venv/bin/pip" install -r "$BASE/requirements-optional.txt"
fi

# 2. Prepare data directory
mkdir -p "$BASE/data"
chmod 700 "$BASE/data"

# 3. Create data/relay.env
ENV_FILE="$BASE/data/relay.env"
if [ -f "$ENV_FILE" ]; then
  echo "[2/5] Found existing $ENV_FILE (keeping as-is)."
else
  echo "[2/5] Configuring Telegram bot token..."
  read -r -s -p "Telegram Bot Token (from @BotFather): " BOT_TOKEN
  echo
  if [ -z "$BOT_TOKEN" ]; then
    echo "Error: Bot token cannot be empty." >&2
    exit 1
  fi
  umask 077
  cat > "$ENV_FILE" <<EOF
TELEGRAM_BOT_TOKEN=$BOT_TOKEN
RELAY_DATA=data
RELAY_ACCOUNT_LABEL=A
RELAY_SERVICE=telegram-agent-relay.service
EOF
  chmod 600 "$ENV_FILE"
  echo "Wrote $ENV_FILE (chmod 600)."
fi

# 4. Create data/routes.json
ROUTES_FILE="$BASE/data/routes.json"
if [ -f "$ROUTES_FILE" ]; then
  echo "[3/5] Found existing $ROUTES_FILE (keeping as-is)."
else
  echo "[3/5] Configuring owner & default AI engine..."
  read -r -p "Your Telegram numeric User ID (owner_id): " OWNER_ID
  read -r -p "Bot username without @ (e.g. my_agent_bot): " BOT_USER
  read -r -p "Allowed group/supergroup chat ID (optional, press Enter for DM-only): " CHAT_ID
  echo "Choose default AI CLI engine:"
  echo "  1) claude (Claude Code CLI)"
  echo "  2) codex  (OpenAI Codex CLI)"
  echo "  3) agy    (Antigravity / Gemini CLI)"
  read -r -p "Select [1-3, default 1]: " ENG_CHOICE
  case "${ENG_CHOICE:-1}" in
    2) DEF_ENGINE="codex"; DEF_MODEL="gpt-5" ;;
    3) DEF_ENGINE="agy"; DEF_MODEL="gemini-4-neon-low" ;;
    *) DEF_ENGINE="claude"; DEF_MODEL="sonnet" ;;
  esac

  "$BASE/.venv/bin/python3" - "$BASE/config.example.json" "$ROUTES_FILE" \
    "$OWNER_ID" "$BOT_USER" "${CHAT_ID:-}" "$DEF_ENGINE" "$DEF_MODEL" <<'PY'
import json, sys, pathlib

src, dst, owner_id, bot_user, chat_id, engine, model = sys.argv[1:8]
cfg = json.loads(pathlib.Path(src).read_text())
cfg["owner_id"] = int(owner_id)
cfg["bot_username"] = bot_user.lstrip("@").strip()
cfg["allowed_chats"] = [int(chat_id)] if chat_id.strip() else []
cfg["default"] = {"engine": engine, "model": model}
pathlib.Path(dst).write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n")
PY
  chmod 600 "$ROUTES_FILE"
  echo "Wrote $ROUTES_FILE (chmod 600)."
fi

# 5. Run health check
echo "[4/5] Running health check (relay.py --check)..."
set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a
"$BASE/.venv/bin/python3" -I -B "$BASE/relay.py" --check || true

# 6. Optional systemd user service installation
echo
read -r -p "[5/5] Install & start systemd user service (telegram-agent-relay.service)? [y/N]: " INSTALL_SVC
if [[ "${INSTALL_SVC:-}" =~ ^[Yy]$ ]]; then
  UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
  mkdir -p "$UNIT_DIR"
  sed "s|__WORKDIR__|$BASE|g" "$BASE/ops/telegram-agent-relay.service.example" \
    > "$UNIT_DIR/telegram-agent-relay.service"
  systemctl --user daemon-reload
  systemctl --user enable --now telegram-agent-relay.service
  systemctl --user status telegram-agent-relay.service --no-pager -n 10
else
  echo "Setup complete! Run manually with:"
  echo "  set -a && . \"$ENV_FILE\" && set +a && \"$BASE/.venv/bin/python3\" -I -B \"$BASE/relay.py\""
fi
