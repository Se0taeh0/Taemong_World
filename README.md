# Taemong World

English | [한국어](README.ko.md)

A self-hosted, standalone **Telegram agent relay** that connects Telegram DMs and forum topics to your local AI coding CLIs — **Claude Code** (`claude`), **OpenAI Codex** (`codex`), and **Google Antigravity** (`agy`, Gemini) — turning each chat topic into an isolated, persistent workspace.

Core runtime runs on the **Python 3.10+ standard library only** (zero required third-party packages), with optional local voice STT (`faster-whisper`), TTS (`edge-tts`), and headless browser automation (`playwright`).

### Supported AI CLIs

You only need **any one** of the following CLIs installed and signed in on your host. Installing **two or more** unlocks per-room switching and automatic rate-limit failover.

| Engine Key | CLI Tool | AI Models |
|---|---|---|
| `claude` | **Claude Code CLI** (`claude`) | Anthropic Claude (`sonnet`, `opus`, etc.) |
| `codex` | **OpenAI Codex CLI** (`codex`) | OpenAI GPT (`gpt-5`, etc.) |
| `agy` | **Google Antigravity CLI** (`agy`) | Google Gemini (`gemini-4-neon`, `gemini-4-hydrogen`, etc.) |

---

## Key Features

- **Multi-Engine Switching & Rate-Limit Failover**: Works with 1 CLI out of the box. When 2+ CLIs (or A/B accounts) are configured, switch per room via `/model` and automatically fail over on rate limits using synced remaining quota, configured usage limits, cooldowns, and observed latency.
- **Built-In Lightweight Web Dashboard**: Zero-dependency web UI (`dashboard.py`) showing live service health, provider quota gauges, room/task status, daily SVG usage charts, memory/history search, cron history, and logs (read-only SQLite access).
- **Topic-Isolated Sessions & Workspaces**: Every Telegram forum topic gets its own persistent conversation history, memory, skills, model selection, and isolated file workspace (`core/edits.py`).
- **Cross-Room Memory & Search**: SQLite (WAL) history + FTS5 cross-room handoff ledger (`core/handoff_store.py`) + Korean-aware TF-IDF recall (`core/memory_rank.py`) + automatic turn compaction.
- **Permission & Guest Isolation**:
  - Owner private rooms vs. shared/guest rooms (`guest_chat`) strictly separated.
  - Unified tool/sandbox policy across all 3 engines (`_native_access`) + positive-grammar command guard (`core/guard.py`).
  - Guest rooms run in read-only sandbox with isolated environments so owner files, memory, and credentials never leak.
- **Real-Time UX & Durable Delivery**:
  - Live progress cards and async draft streaming (`core/work_card.py`) with per-chat Telegram 429 flood backoff.
  - Checkpoint-based durable reply queue (`core/delivery.py`) and edit/cancel handling (`core/control.py`).
- **Safe Self-Restart & Cron Automation**:
  - Graceful drain + lock-protected restart worker (`ops/self_restart.sh`, `scripts/restart_guard.py`) so in-flight jobs finish before restart.
  - Built-in cron scheduler (`jobs.json`) and non-AI quota sync (`core/quota_sync.py`).
- **Offline Seccomp-Isolated Tests**: `offline.sh` runs the full test suite inside temporary copies with network sockets blocked via `libseccomp`.

---

## Architecture

```text
Telegram Updates (messages / edits / files / voice)
   │
   ▼  intake.py (durable SQLite queue) + optional faster-whisper STT
Room & Permission Router
   │  control.py (owner topic / shared room / guest room, cancel & parallel dispatch)
   ▼
Context & Memory Assembly
   │  store.py (WAL history, summaries, ctx dedup) + handoff_store.py (FTS5) + memory_rank.py
   ▼
Multi-AI Execution & Security Guard
   │  relay.py (Claude / Codex / AGY, warm pool, auto-compact, failover) + guard.py
   ▼
Streaming & Durable Delivery
   │  work_card.py (progress card + DraftStreamer) + delivery.py (checkpointed queue)
   ▼
Background Operations
      quota_sync.py (/usage) · jobs.json (cron) · ops/self_restart.sh (graceful restart)
```

---

## Prerequisites

1. **Linux** with **Python 3.10+** (on Windows, use WSL Ubuntu).
2. A **dedicated Telegram bot token**, created with `/newbot` in [@BotFather](https://t.me/BotFather).
3. At least **one** AI coding CLI installed: `claude`, `codex` or `agy`. You can log in from the wizard.

---

## Installation (Setup Wizard)

### One-line install (Ubuntu · WSL Ubuntu)

Works on a fresh Ubuntu. It installs base packages, downloads the project to `~/Taemong_World`, and opens the setup window when a desktop is available. In the **Install AI providers** step you can install Claude Code, Codex CLI (GPT), and Antigravity CLI (Gemini) with a click.

```bash
curl -fsSL https://raw.githubusercontent.com/Se0taeh0/Taemong_World/main/install.sh | bash
```

### Manual install

```bash
git clone https://github.com/Se0taeh0/Taemong_World.git
cd Taemong_World
python3 setup_wizard/wizard.py
```

Follow the prompts (the terminal wizard is in Korean; the desktop window also offers English):

1. **Choose and log in to an AI**: the wizard finds installed CLIs and lets you pick models.
2. **Connect Telegram**: enter the bot token, then send the one-time code to your bot to verify it is you. No need to look up your numeric ID.
3. **Review and save**: settings are stored in `data/`, readable only by you.
4. **Test and run**: start now, or register the bot to start at login (`systemd --user`).

When it finishes, send "hi" to your bot in a private chat and check that it replies.

### Desktop window

| Environment | How to run |
|---|---|
| Linux desktop | `python3 setup_wizard/wizard.py gui` (needs Tkinter: `sudo apt install python3-tk`) |
| Windows + WSL | Clone into your WSL home folder, then run `\\wsl.localhost\Ubuntu\home\<user>\Taemong_World\setup_wizard\wizard_windows.py` with Windows Python |

### After installing

| To do this | Do this |
|---|---|
| Add or change AIs, renew the token, check status, disable autostart | Run `python3 setup_wizard/wizard.py` again |
| Run in a terminal | `python3 setup_wizard/wizard.py start` |
| Add voice and browser features | `python3 -m venv .venv && .venv/bin/pip install -r requirements-optional.txt`, then restart the bot |
| Use groups and topics | Add the group chat ID to `allowed_chats` in `data/routes.json` and restart (the wizard sets up private chat only) |

> `setup.sh` is a manual installer that also asks for a group chat ID and a web dashboard service. It uses a different service name and settings format, so **pick one installer and do not mix them**.

### Web Dashboard

Inspect live room states, provider quota gauges, usage charts, memory/history search, cron status, and logs from your browser (zero extra dependencies, strictly read-only SQLite access):

```bash
python3 dashboard.py --port 8787
# Optional: protect with a token and/or enable safe restart button
DASHBOARD_TOKEN=my-secret python3 dashboard.py --port 8787 --allow-control
```

Open `http://127.0.0.1:8787` (use SSH port forwarding `ssh -L 8787:127.0.0.1:8787 user@server` when running on a remote host).

---

## Configuration (`data/routes.json`)

Start from [`examples/config.example.json`](examples/config.example.json). Key fields:

| Field | Description |
|---|---|
| `owner_id` | Your numeric Telegram user ID (full control in private rooms) |
| `bot_username` | Bot username without `@` |
| `allowed_chats` | Array of allowed Telegram group/supergroup chat IDs |
| `guest_chat` | Optional shared/guest group chat ID (strictly read-only & isolated; set `0` to disable) |
| `wake_words` | Trigger keywords in guest/group rooms (e.g., `["relay"]`) |
| `default` | Default engine & model (`{"engine": "claude", "model": "sonnet"}`) |
| `choices` | Engines/models selectable via `/model` |
| `rooms` | Optional per-topic model overrides and display names |
| `share_all_topics` | `true` shares recent questions and answers between all of the owner's group topics, new ones included (guest rooms never) |
| `share_rooms` | Rooms to share when `share_all_topics` is off (`["<chat_id>:<topic_id>"]`) |
| `excluded_share_topics` | Topic IDs that never share (`["<topic_id>"]`) |
| `switch_history_chars` | Conversation passed on when the model changes, in characters (max 40000, `0` disables) |
| `reply_style` | Optional custom reply tone/formatting instruction for private rooms |
| `max_task_tokens` | Token cap per message. Cached rereads count as a tenth; work stops above the cap (`0` disables) |
| `auto_compact` / `compact_after_turns` | Automatically summarize & reset sessions after N turns |
| `allow_external` | Enable optional Gmail / Notion / Browser / SSH adapters |

---

## Telegram Commands

| Command | Purpose |
|---|---|
| `/model` | Switch AI engine/model for the current room |
| `/new` / `/reset` | Start a fresh session in the current room (shows model, reasoning and remaining quota) |
| `/compact` | Summarize current context and compress session history |
| `/claude`, `/gpt`, `/gemini` | Switch this room's AI directly (e.g. `/claude opus`) |
| `/usage` | Show total token usage and synced provider quotas |
| `/memory` | Inspect or save memories shared across the owner's rooms |
| `/teach` / `/erase` | Save a shared skill (plain-language requests also work) / erase this room's local history |
| `/common` | Inspect or toggle cross-room shared context |
| `/search` | Search room history / shared handoffs |
| `/gmail` / `/notion` / `/vault` | Optional external search adapters (owner-only, requires `allow_external: true`) |
| `/open` / `/click` | Optional isolated browser broker commands |
| `/restart` | Trigger a graceful, drain-protected restart |

Compare token use with the same model, tasks and starting context. Divide total input and output tokens by the number of measured requests. Report cached reads separately when available. A smaller source tree alone does not establish runtime savings.

---

## Running Tests

The test suite runs offline in isolated temporary copies with network syscalls blocked via `libseccomp`:

```bash
./offline.sh
```

> Note: `offline.sh` requires `libseccomp.so.2` (standard on Ubuntu/Debian).

---

## Repository Layout

| Path | Role |
|---|---|
| `relay.py` | Main runtime: polling, routing, multi-AI execution, caching, compaction |
| `core/intake.py` / `core/control.py` | Durable inbound queue, room concurrency, task cancellation & modes |
| `core/store.py` / `core/handoff_store.py` / `core/memory_rank.py` | SQLite history, FTS5 cross-room handoffs, TF-IDF memory ranking |
| `core/work_card.py` / `core/delivery.py` | Progress cards, async draft streaming, checkpointed reply queue |
| `core/guard.py` / `core/edits.py` / `core/broker.py` | Positive-grammar command guard, per-room workspaces, isolated browser broker |
| `core/adapters.py` / `core/quota_sync.py` / `core/lane_rank.py` | External adapters, non-AI quota sync, failover lane ranking |
| `core/recovery.py` / `scripts/restart_guard.py` | Post-restart recovery notifications & drain-safe restart worker |
| `ops/` | Systemd unit template and self-restart / operational scripts |
| `setup_wizard/` | Setup wizard (terminal, desktop window, Windows WSL) |
| `setup.sh` / `offline.sh` | Manual installer and seccomp-isolated test runner |
| `tests/` / `examples/` | Test suites and sample configuration |
| `dashboard.py` | Standalone zero-dependency web dashboard (overview, quotas, rooms, charts, search, logs) |

---

## License

[MIT](LICENSE)

