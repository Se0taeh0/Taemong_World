# 태몽월드 (Taemong World)

[English](README.md) | 한국어

내 서버(또는 PC)에 설치된 AI 코딩 CLI — **Claude Code**(`claude`), **OpenAI Codex**(`codex`), **Google Antigravity**(`agy`, Gemini) — 를 하나의 텔레그램 봇에 연결해, 텔레그램 DM과 포럼 토픽방을 독립적인 AI 작업 공간으로 만들어 주는 **독립형 텔레그램 에이전트 중계 시스템**입니다.

핵심 런타임은 **Python 3.10+ 표준 라이브러리만으로 동작**(필수 외부 패키지 0개)하며, 필요에 따라 로컬 음성 받아쓰기(`faster-whisper`), 음성 답변(`edge-tts`), 웹 브라우저 자동화(`playwright`)를 선택 설치할 수 있습니다.

### 지원하는 AI 코딩 CLI

아래 3가지 중 **하나만 설치·로그인**되어 있어도 바로 사용할 수 있습니다. **2개 이상**을 함께 로그인해 두면 방별 전환과 한도 초과 시 자동 전환(Failover)까지 동작합니다.

| 엔진 키 | CLI 도구 | 실행되는 AI 모델 |
|---|---|---|
| `claude` | **Claude Code CLI** (`claude`) | Anthropic Claude (`sonnet`, `opus` 등) |
| `codex` | **OpenAI Codex CLI** (`codex`) | OpenAI GPT (`gpt-5` 등) |
| `agy` | **Google Antigravity CLI** (`agy`) | Google Gemini (`gemini-4-neon`, `gemini-4-hydrogen` 등) |

---

## 주요 기능

- **멀티-AI 방별 전환 & 한도 초과 자동 전환 (Failover)**: CLI 1개만 있어도 바로 동작합니다. 2개 이상(또는 A/B 멀티 계정)을 연결해 두면 방마다 `/model`로 엔진을 바꾸고, 한도 초과 시 동기화된 잔여 한도·사용량·쿨다운·응답 속도를 기준으로 여유 있는 대체 모델/계정으로 자동 전환합니다.
- **내장 경량 웹 대시보드**: 외부 패키지 없이 브라우저로 서비스 상태, AI 잔여 한도 게이지, 방/작업 현황, 일별 사용량 차트, 기억·대화 검색, 크론 결과, 실시간 로그를 조회할 수 있습니다 (`dashboard.py`, SQLite 읽기 전용 접속).
- **토픽별 독립 세션 & 작업공간**: 텔레그램 포럼 토픽마다 대화 이력, 기억, 스킬, 선택 모델, 파일 작업 디렉터리(`core/edits.py`)가 완전히 분리됩니다.
- **방 간 기억 검색 & 자동 압축**: SQLite(WAL) 대화 기록 + FTS5 방 간 작업 인계 검색(`core/handoff_store.py`) + 한국어 조사·유사도 기반 TF-IDF 기억 랭킹(`core/memory_rank.py`) + 지정 턴 수 도달 시 자동 요약 압축.
- **권한 & 손님방 격리**:
  - 오너 개인방과 공용/손님방(`guest_chat`)의 권한과 컨텍스트를 엄격히 분리합니다.
  - 3개 엔진 공통 권한 정책(`_native_access`)과 허용 문법 기반 명령 가드(`core/guard.py`)를 적용합니다.
  - 손님방은 읽기 전용 샌드박스로 격리되어 오너의 개인 파일·기억·비밀키가 유출되지 않습니다.
- **실시간 UX & 내구 답장 큐**:
  - 구조화된 진행 카드와 비동기 실시간 스트리밍(`core/work_card.py`), 텔레그램 429 제한 자동 백오프.
  - 메시지 단위 체크포인트가 있는 내구 답장 큐(`core/delivery.py`)와 메시지 수정/취소 제어(`core/control.py`).
- **무중단 자체 재시작 & 크론 자동화**:
  - 실행 중인 작업과 답장 큐가 모두 끝난 뒤 안전하게 재시작하는 드레인 가드(`ops/self_restart.sh`, `scripts/restart_guard.py`).
  - 내장 크론 스케줄러(`jobs.json`) 및 AI 호출 없는 사용량 동기화(`core/quota_sync.py`).
- **네트워크 차단 격리 테스트**: `offline.sh`가 `libseccomp`로 네트워크 소켓을 차단한 임시 복사본에서 전체 테스트 스위트를 실행합니다.

---

## 전체 아키텍처

```text
텔레그램 수신 (메시지 / 수정 / 파일 / 음성)
   │
   ▼  intake.py (SQLite 영속 큐) + 선택 faster-whisper 로컬 STT
방·권한 라우팅 & 작업 제어
   │  control.py (오너 토픽방 / 공용방 / 손님방, 취소·병렬 처리)
   ▼
기억 & 컨텍스트 조립
   │  store.py (WAL 기록·요약·중복제거) + handoff_store.py (FTS5) + memory_rank.py
   ▼
멀티-AI 실행 & 보안 가드
   │  relay.py (Claude / Codex / AGY, 워밍풀·자동압축·Failover) + guard.py
   ▼
실시간 스트리밍 & 내구 전송
   │  work_card.py (진행 카드·DraftStreamer) + delivery.py (체크포인트 재전송)
   ▼
백그라운드 운영 자동화
      quota_sync.py (/usage) · jobs.json (크론) · ops/self_restart.sh (안전 재시작)
```

---

## 사전 준비

1. **Linux** + **Python 3.10 이상** (Ubuntu ARM64/x86_64 검증 완료, 백그라운드 상주 시 `systemd --user` 사용)
2. [@BotFather](https://t.me/BotFather)에서 발급한 **텔레그램 봇 토큰**
3. 본인 **텔레그램 숫자 User ID** (`@userinfobot` 등에서 확인)
4. 아래 AI 코딩 CLI 중 **최소 1개 이상** 설치 및 로그인:
   - `claude` — **Claude Code CLI** (Anthropic Claude)
   - `codex` — **OpenAI Codex CLI** (OpenAI GPT)
   - `agy` — **Google Antigravity CLI** (Google Gemini)

---

## 빠른 시작 (3분 설치)

```bash
git clone https://github.com/Se0taeh0/Taemong_World.git
cd Taemong_World
chmod +x setup.sh
./setup.sh
```

`setup.sh`가 다음 과정을 순서대로 자동 설정합니다:
1. `.venv` 가상환경 생성 (음성 STT/TTS·Playwright 선택 설치 가능)
2. 텔레그램 봇 토큰을 `data/relay.env` (`chmod 600`)에 저장
3. `examples/config.example.json`을 바탕으로 `data/routes.json` (`chmod 600`) 생성
4. `relay.py --check`로 실행 환경·바이너리 자동 진단
5. 원할 경우 `systemd --user` 서비스(`telegram-agent-relay.service`) 등록 및 즉시 시작

### 수동 실행 (systemd 없이 테스트할 때)

```bash
set -a && source data/relay.env && set +a
.venv/bin/python3 -I -B relay.py
```

### 경량 웹 대시보드

외부 패키지 없이 브라우저에서 방별 상태, AI 엔진 잔여 한도 게이지, 일별 사용량 차트, 기억·대화 검색, 크론 결과, 실시간 로그를 한눈에 볼 수 있습니다 (SQLite 읽기 전용 접속으로 봇 동작에 영향 없음):

```bash
python3 dashboard.py --port 8787
# 선택: 접속 토큰 보호 및 안전 재시작 버튼 활성화
DASHBOARD_TOKEN=my-secret python3 dashboard.py --port 8787 --allow-control
```

브라우저에서 `http://127.0.0.1:8787` 접속 (원격 서버에서는 `ssh -L 8787:127.0.0.1:8787 user@server` 포트포워딩으로 안전하게 접속하세요).

---

## 주요 설정 (`data/routes.json`)

[`examples/config.example.json`](examples/config.example.json)을 참고해 설정합니다.

| 항목 | 설명 |
|---|---|
| `owner_id` | 본인 텔레그램 숫자 ID (개인방 전체 제어 권한) |
| `bot_username` | `@`를 뺀 봇 사용자명 |
| `allowed_chats` | 허용할 그룹/슈퍼그룹 chat ID 배열 |
| `guest_chat` | 손님방/공용방 chat ID (읽기 전용 격리, 미사용 시 `0`) |
| `wake_words` | 공용방에서 봇을 부르는 호출어 목록 (예: `["relay"]`) |
| `default` | 기본 엔진·모델 (`{"engine": "claude", "model": "sonnet"}`) |
| `choices` | `/model` 명령으로 선택 가능한 엔진·모델 목록 |
| `rooms` | 토픽별 개별 모델 지정 및 방 이름 설정 |
| `share_all_topics` | `true`면 새로 만든 방까지 소유자 그룹의 모든 주제방이 최근 질문과 답을 공유 (손님방 제외) |
| `share_rooms` | `share_all_topics`를 끈 경우 공유할 방 목록 (`["<chat_id>:<topic_id>"]`) |
| `excluded_share_topics` | 공유에서 뺄 주제방 번호 (`["<topic_id>"]`) |
| `switch_history_chars` | 모델을 바꿀 때 넘길 대화 글자 수 (최대 40000, `0`이면 끔) |
| `reply_style` | 개인방 답변 말투·형식 커스텀 지침 (선택) |
| `auto_compact` / `compact_after_turns` | 일정 턴 수마다 자동 요약 및 세션 압축 |
| `allow_external` | Gmail · Notion · 브라우저 · SSH 어댑터 활성화 여부 |

---

## 텔레그램 명령어

| 명령어 | 기능 |
|---|---|
| `/model` | 현재 방의 AI 엔진/모델 변경 |
| `/new` / `/reset` | 현재 방 세션 초기화 |
| `/compact` | 현재 대화 요약 및 컨텍스트 압축 |
| `/claude`, `/gpt`, `/gemini` | 이 방의 AI를 바로 전환 (예: `/claude opus`) |
| `/usage` | 총 토큰 사용량 및 연동 프로바이더 잔여 한도 조회 |
| `/memory` | 저장된 기억 조회 (소유자의 모든 방 공유) |
| `/teach` / `/erase` | 공용 스킬 저장("앞으로 ~해"처럼 말로 해도 저장) / 현재 방의 로컬 이력 삭제 |
| `/common` | 방 간 공유 컨텍스트 조회 및 설정 |
| `/search` | 방 이력 및 공유 인계 기록 검색 |
| `/gmail` / `/notion` / `/vault` | 선택형 외부 검색 어댑터 (오너 전용, `allow_external: true` 필요) |
| `/open` / `/click` | 선택형 격리 브라우저 브로커 명령 |
| `/restart` | 진행 중 작업 완료 후 안전 재시작 |

토큰 사용량은 모델과 작업, 시작 문맥을 동일하게 맞춰 비교합니다. 입력과 출력 토큰 합계를 사용량이 기록된 요청 수로 나누고, 캐시 읽기 수가 제공되면 별도로 표시합니다. 코드 규모만으로 실행 시 절감률을 판단할 수 없습니다.

---

## 격리 테스트 실행

네트워크를 차단한 임시 복사본 환경에서 전체 테스트를 실행합니다:

```bash
./offline.sh
```

> 참고: `offline.sh`는 `libseccomp.so.2`(Ubuntu/Debian 기본 포함)를 사용합니다.

---

## 폴더 구조

| 폴더 | 내용 |
|---|---|
| `relay.py`, `dashboard.py` | 실행 파일 (봇, 웹 대시보드) |
| `core/` | 봇 내부 모듈: 큐, 저장, 전송, 보안 가드, 한도, 미디어 |
| `setup_wizard/` | 설치 마법사 (터미널, 데스크톱, 윈도우) |
| `tests/` | 테스트와 테스트 자료, `offline.sh`로 실행 |
| `examples/` | 설정 예시 파일 |
| `ops/`, `scripts/` | 서비스 설정, 재시작 도구 |

## 폴더 구조

| 경로 | 역할 |
|---|---|
| `relay.py` | 메인 런타임 (폴링, 라우팅, 멀티-AI 실행, 캐시, 자동 압축) |
| `core/intake.py` / `core/control.py` | 영속 수신 큐, 방 병렬 제어, 취소 및 실행 모드 관리 |
| `core/store.py` / `core/handoff_store.py` / `core/memory_rank.py` | SQLite 기록, FTS5 방 간 인계 검색, TF-IDF 기억 랭킹 |
| `core/work_card.py` / `core/delivery.py` | 진행 카드, 비동기 스트리밍, 체크포인트 답장 큐 |
| `core/guard.py` / `core/edits.py` / `core/broker.py` | 명령어 보안 가드, 방별 작업공간, 격리 브라우저 브로커 |
| `core/adapters.py` / `core/quota_sync.py` / `core/lane_rank.py` | 외부 어댑터, 비AI 한도 동기화, Failover 모델 랭킹 |
| `core/recovery.py` / `scripts/restart_guard.py` | 재시작 복구 알림 및 드레인 보호 재시작 워커 |
| `ops/` | systemd 서비스 템플릿 및 자체 재시작/운영 스크립트 |
| `setup.sh` / `offline.sh` | 대화형 설치 스크립트 및 seccomp 격리 테스트 러너 |
| `dashboard.py` | 독립형 경량 웹 대시보드 (상태·한도·방 현황·사용량 차트·기억 검색·로그) |

---

## 라이선스

[MIT](LICENSE)
