#!/usr/bin/env bash
set -euo pipefail

BASE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$BASE"

echo "=== Taemong World Setup ==="
echo "Install directory: $BASE"
echo

# 0. Detect installed AI coding CLIs
HAS_CLAUDE=$(command -v claude >/dev/null 2>&1 && echo "installed" || echo "not found")
HAS_CODEX=$(command -v codex >/dev/null 2>&1 && echo "installed" || echo "not found")
HAS_AGY=$(command -v agy >/dev/null 2>&1 && echo "installed" || echo "not found")
echo "Detected AI CLIs on this host:"
echo "  - claude (Claude Code CLI):       [$HAS_CLAUDE]"
echo "  - codex  (OpenAI Codex CLI):      [$HAS_CODEX]"
echo "  - agy    (Google Antigravity):    [$HAS_AGY]"
if [ "$HAS_CLAUDE" = "not found" ] && [ "$HAS_CODEX" = "not found" ] && [ "$HAS_AGY" = "not found" ]; then
  echo "Warning: No supported AI CLI found in PATH yet. Install and log in to at least one before starting the bot."
fi
echo

# 1. Create Python virtualenv
if [ ! -d "$BASE/.venv" ]; then
  echo "[1/6] Creating Python virtual environment (.venv)..."
  python3 -m venv "$BASE/.venv"
else
  echo "[1/6] Using existing virtual environment (.venv)."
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
  echo "[2/6] Found existing $ENV_FILE (keeping as-is)."
else
  echo "[2/6] Configuring Telegram bot token..."
  echo "      (Get one from @BotFather on Telegram)"
  read -r -s -p "Telegram Bot Token: " BOT_TOKEN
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
  echo "[3/6] Found existing $ROUTES_FILE (keeping as-is)."
else
  echo "[3/6] Configuring owner & default AI engine..."
  echo "      (Find your numeric ID via @userinfobot on Telegram)"
  read -r -p "Your Telegram numeric User ID (owner_id): " OWNER_ID
  read -r -p "Bot username without @ (e.g. my_agent_bot): " BOT_USER
  read -r -p "Allowed group/supergroup chat ID (optional, press Enter for DM-only): " CHAT_ID
  echo "Choose default AI CLI engine:"
  echo "  1) claude (Claude Code CLI)     [$HAS_CLAUDE]"
  echo "  2) codex  (OpenAI Codex CLI)    [$HAS_CODEX]"
  echo "  3) agy    (Google Antigravity)  [$HAS_AGY]"
  read -r -p "Select [1-3, default 1]: " ENG_CHOICE
  case "${ENG_CHOICE:-1}" in
    2) DEF_ENGINE="codex"; DEF_MODEL="gpt-5" ;;
    3) DEF_ENGINE="agy"; DEF_MODEL="gemini-4-neon-low" ;;
    *) DEF_ENGINE="claude"; DEF_MODEL="sonnet" ;;
  esac

  "$BASE/.venv/bin/python3" - "$BASE/examples/config.example.json" "$ROUTES_FILE" \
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
echo "[4/6] Running health check (relay.py --check)..."
set -a
# shellcheck source=/dev/null
. "$ENV_FILE"
set +a
"$BASE/.venv/bin/python3" -I -B "$BASE/relay.py" --check || true

# 6. Optional systemd user service installation (Relay)
UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
echo
read -r -p "[5/6] Install & start systemd user service (telegram-agent-relay.service)? [y/N]: " INSTALL_SVC
if [[ "${INSTALL_SVC:-}" =~ ^[Yy]$ ]]; then
  mkdir -p "$UNIT_DIR"
  sed "s|__WORKDIR__|$BASE|g" "$BASE/ops/telegram-agent-relay.service.example" \
    > "$UNIT_DIR/telegram-agent-relay.service"
  systemctl --user daemon-reload
  systemctl --user enable --now telegram-agent-relay.service
  systemctl --user status telegram-agent-relay.service --no-pager -n 10 || true
else
  echo "You can run Taemong World manually with:"
  echo "  set -a && . \"$ENV_FILE\" && set +a && \"$BASE/.venv/bin/python3\" -I -B \"$BASE/relay.py\""
fi

# 7. Optional Web Dashboard setup (authenticated)
echo
read -r -p "[6/6] Install & start authenticated Web Dashboard service (port 8787)? [y/N]: " INSTALL_DASH
if [[ "${INSTALL_DASH:-}" =~ ^[Yy]$ ]]; then
  read -r -p "Dashboard bind host [default 127.0.0.1]: " DASH_HOST
  DASH_HOST="${DASH_HOST:-127.0.0.1}"
  read -r -p "Dashboard port [default 8787]: " DASH_PORT
  DASH_PORT="${DASH_PORT:-8787}"
  DASH_ENV="$BASE/data/dashboard.env"
  if [ ! -f "$DASH_ENV" ]; then
    umask 077
    DASH_TOK=$("$BASE/.venv/bin/python3" -c 'import secrets; print(secrets.token_urlsafe(24))')
    printf 'DASHBOARD_TOKEN=%s\n' "$DASH_TOK" > "$DASH_ENV"
    chmod 600 "$DASH_ENV"
    echo "Generated dashboard login token (saved in $DASH_ENV):"
    echo "  DASHBOARD_TOKEN=$DASH_TOK"
  fi
  mkdir -p "$UNIT_DIR"
  sed -e "s|__WORKDIR__|$BASE|g" \
      -e "s|__DASH_HOST__|$DASH_HOST|g" \
      -e "s|__DASH_PORT__|$DASH_PORT|g" \
      "$BASE/ops/telegram-agent-dashboard.service.example" \
      > "$UNIT_DIR/telegram-agent-dashboard.service"
  systemctl --user daemon-reload
  systemctl --user enable --now telegram-agent-dashboard.service
  echo "Dashboard ready at: http://${DASH_HOST}:${DASH_PORT}"
fi

echo
echo "Setup complete!"
