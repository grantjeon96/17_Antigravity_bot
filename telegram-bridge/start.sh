#!/bin/bash
# ═══════════════════════════════════════════════════════════
#  🚀 start.sh — Antigravity IDE Telegram Bridge 런처
#
#  브리지 서버를 시작합니다.
#  첫 실행 시 자동으로 의존성을 설치합니다.
#
#  Usage:
#    bash start.sh                # 포그라운드 실행
#    bash start.sh --background   # 백그라운드 실행
#    bash start.sh --stop         # 백그라운드 서버 종료
#    bash start.sh --setup        # 봇 설정 가이드 표시
# ═══════════════════════════════════════════════════════════

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

PID_FILE="${SCRIPT_DIR}/.bridge.pid"
LOG_FILE="${SCRIPT_DIR}/bridge.log"

# 색상
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
RED='\033[0;31m'
NC='\033[0m' # No Color

banner() {
    echo ""
    echo -e "${GREEN}╔══════════════════════════════════════════════════╗${NC}"
    echo -e "${GREEN}║  🌉 Antigravity IDE — Telegram Bridge Server    ║${NC}"
    echo -e "${GREEN}╚══════════════════════════════════════════════════╝${NC}"
    echo ""
}

install_deps() {
    echo -e "${YELLOW}📦 의존성 확인 중...${NC}"
    if python3 -c "import telegram" 2>/dev/null; then
        echo -e "${GREEN}✅ python-telegram-bot 설치 확인됨${NC}"
    else
        echo -e "${YELLOW}📦 python-telegram-bot 설치 중...${NC}"
        pip3 install -r requirements.txt
    fi
    echo ""
}

start_foreground() {
    banner
    install_deps
    echo -e "${GREEN}🚀 브리지 서버 시작 (Ctrl+C로 종료)${NC}"
    echo ""
    python3 bridge_server.py
}

start_background() {
    banner
    install_deps

    if [ -f "$PID_FILE" ]; then
        local pid=$(cat "$PID_FILE")
        if kill -0 "$pid" 2>/dev/null; then
            echo -e "${YELLOW}⚠️ 이미 실행 중입니다 (PID: $pid)${NC}"
            echo "   종료: bash start.sh --stop"
            return
        fi
    fi

    echo -e "${GREEN}🚀 브리지 서버 백그라운드 시작${NC}"
    nohup python3 bridge_server.py > "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"
    echo -e "${GREEN}✅ PID: $(cat "$PID_FILE")${NC}"
    echo -e "${GREEN}📄 로그: ${LOG_FILE}${NC}"
    echo ""
    echo "종료: bash start.sh --stop"
    echo "로그: tail -f ${LOG_FILE}"
}

stop_server() {
    if [ ! -f "$PID_FILE" ]; then
        echo -e "${YELLOW}⚠️ 실행 중인 서버를 찾을 수 없습니다.${NC}"
        return
    fi

    local pid=$(cat "$PID_FILE")
    if kill -0 "$pid" 2>/dev/null; then
        kill "$pid"
        rm -f "$PID_FILE"
        echo -e "${GREEN}✅ 서버 종료됨 (PID: $pid)${NC}"
    else
        rm -f "$PID_FILE"
        echo -e "${YELLOW}⚠️ 프로세스가 이미 종료되어 있습니다.${NC}"
    fi
}

# ── CLI 분기 ──────────────────────────────────────────────
case "${1}" in
    --background|-b)
        start_background
        ;;
    --stop|-s)
        stop_server
        ;;
    --setup)
        python3 bridge_server.py --setup
        ;;
    *)
        start_foreground
        ;;
esac
