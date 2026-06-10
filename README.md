# 🌉 Antigravity IDE Telegram Bridge System

외부에서 텔레그램 챗봇(@Anhj_antigravity_bot)을 통해 **Antigravity IDE 에이전트**에게 작업을 직접 요청하고, 수행이 완료되면 요약 보고서를 텔레그램 메시지로 받아볼 수 있도록 구축한 양방향 브리지(Bridge) 시스템입니다.

이 시스템을 이용하면 모바일이나 외부 환경에서도 로컬 컴퓨터에 켜져 있는 코딩 에이전트에게 소스 코드 분석, 수정, 명령 실행 등의 다양한 태스크를 안전하게 위임할 수 있습니다.

---

## 🏗️ 시스템 구조

```
📱 텔레그램 (@Anhj_antigravity_bot)
    ↕ 메시지 송수신 (python-telegram-bot)
🌉 Bridge Server (bridge_server.py)
    ↕ JSON 파일 동기화
📂 Queue 디렉토리 (pending ➡️ processing ➡️ completed)
    ↕ 1회성 타이머 감시 (Silent Queue Watcher)
🤖 Antigravity IDE 에이전트
    ↕ 작업 결과물 작성
📤 텔레그램으로 완료 보고서 자동 회신
```

---

## 📂 주요 파일 구성 및 역할

| 파일 경로 | 역할 |
|---|---|
| [telegram-bridge/bridge_server.py](file:///Volumes/Expansion/AI%20Project/16.Antigravity%20Agent/telegram-bridge/bridge_server.py) | 텔레그램 봇 API 통신, 명령어 처리, 파일 큐 관리 데몬 서버 |
| [telegram-bridge/complete_task.py](file:///Volumes/Expansion/AI%20Project/16.Antigravity%20Agent/telegram-bridge/complete_task.py) | 에이전트가 수행한 결과를 큐에 등록하고 completed로 이동해 주는 헬퍼 |
| [telegram-bridge/watch_queue.sh](file:///Volumes/Expansion/AI%20Project/16.Antigravity%20Agent/telegram-bridge/watch_queue.sh) | 큐 수동 확인 및 정지(stuck) 작업 자동 pending 복구용 스크립트 |
| [telegram-bridge/start.sh](file:///Volumes/Expansion/AI%20Project/16.Antigravity%20Agent/telegram-bridge/start.sh) | 브리지 데몬 서버 간편 구동 스크립트 (`--background` / `--stop` 지원) |
| [.vscode/settings.json](file:///.vscode/settings.json) | **이 워크스페이스 전용** 무인 명령 자동 실행(Accept 팝업 생략) 및 샌드박스 비활성화 설정 |
| [telegram-bridge/.last_user_activity](file:///Volumes/Expansion/AI%20Project/16.Antigravity%20Agent/telegram-bridge/.last_user_activity) | 사용자 채팅 감지를 통한 자동 스케줄러 양보 제어 상태 파일 |

---

## ⚙️ 주요 기능 및 특징

### 1. 🔒 보안 (chat_id 검증)
* 사전에 승인된 사용자의 `chat_id` (config.json)만 명령어를 보낼 수 있도록 인증 장치가 마련되어 있어 안전합니다.

### 2. ⚡ 사용자 작업 양보 (User-Yielding One-shot Timer)
* 사용자가 채팅창에서 에이전트와 직접 대화할 때는 백그라운드 큐 감시가 완전히 **일시정지**하여 사용자의 타이핑 흐름을 가로채거나 방해하지 않습니다.
* 사용자가 5분 이상 동작이 없는 유휴(Idle) 상태가 되면 90초 단위로 큐 감시 타이머가 활성화됩니다.

### 3. 🤫 완전 무소음(Silent) 큐 감시
* 큐 상태를 감시할 때 어떠한 승인 팝업(Accept Dialog)이나 알림을 띄우지 않고 빌트인 도구만 사용하여 완전히 조용히 실행됩니다.

### 4. 🔄 예외 및 Rate Limit 복구 (Timeout Recovery)
* 에이전트의 API Quota 초과(Rate Limit) 등의 이슈로 작업이 중간에 멈췄을 경우(`processing` 폴더에 10분 이상 잔류), 해당 파일은 `retry_count`를 기록하고 자동으로 `pending`으로 리셋되어 자동 복구됩니다.
* 사용자가 텔레그램에서 `/retry` 또는 `/retry <task_id>`를 입력하여 수동으로 재시도를 내릴 수도 있습니다.

---

## 🚀 시작하기

### 1. 환경 설정
프로젝트 내의 [telegram-bridge/config.json](file:///Volumes/Expansion/AI%20Project/16.Antigravity%20Agent/telegram-bridge/config.json) 파일에 텔레그램 봇 토큰 및 허용된 사용자 ID를 설정합니다:
```json
{
  "TELEGRAM_BOT_TOKEN": "YOUR_BOT_TOKEN",
  "ALLOWED_CHAT_IDS": [ YOUR_CHAT_ID ],
  "QUEUE_DIR": "./queue",
  "POLL_INTERVAL": 2,
  "MAX_RESPONSE_LENGTH": 4000,
  "LANGUAGE": "ko"
}
```

### 2. 브리지 서버 구동
백그라운드에서 텔레그램 대기 모드를 시작하려면 터미널에서 다음 명령을 실행합니다:
```bash
cd "/Volumes/Expansion/AI Project/16.Antigravity Agent/telegram-bridge"
bash start.sh --background
```
* **서버 상태 확인**: `tail -f bridge.log`
* **서버 종료**: `bash start.sh --stop`

---

## 📱 텔레그램 명령어 가이드

* `/status`: 서버의 정상 동작 상태 및 누적 대기/처리 중/완료 작업 건수 확인
* `/tasks`: 현재 큐에 있는 작업 목록 조회 (ID, 상태, 재시도 횟수 등)
* `/recent`: 최근 완료되어 회신된 결과물 요약 리포트 확인
* `/retry <task_id>`: 멈춰 있는 특정 작업 강제 대기열 리셋
* `/cancel <task_id>`: 진행 중이거나 대기 중인 특정 작업 취소
