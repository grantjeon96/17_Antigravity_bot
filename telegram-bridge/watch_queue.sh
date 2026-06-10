#!/bin/bash
# ═══════════════════════════════════════════════════════════
#  🔍 watch_queue.sh — Antigravity IDE 에이전트용 큐 감시
#
#  Antigravity IDE의 /schedule cron 또는 터미널에서 실행하여
#  pending 큐에 새 작업이 있는지 확인합니다.
#
#  사용법:
#    bash watch_queue.sh           # 한 번 확인
#    bash watch_queue.sh --loop    # 5초 간격 반복 확인 (디버그용)
# ═══════════════════════════════════════════════════════════

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
QUEUE_DIR="${SCRIPT_DIR}/queue"
PENDING="${QUEUE_DIR}/pending"
PROCESSING="${QUEUE_DIR}/processing"
COMPLETED="${QUEUE_DIR}/completed"

# 디렉토리 확인
mkdir -p "$PENDING" "$PROCESSING" "$COMPLETED"

check_queue() {
    # processing 디렉토리에서 10분 이상 지난 작업 감시 및 복구
    while read -r proc_file; do
        if [ ! -f "$proc_file" ]; then
            continue
        fi
        is_stuck=$(python3 -c "
import os, time
mtime = os.path.getmtime('${proc_file}')
if time.time() - mtime > 600:
    print('yes')
else:
    print('no')
" 2>/dev/null)

        if [ "$is_stuck" = "yes" ]; then
            filename=$(basename "$proc_file")
            task_id=$(echo "$filename" | sed 's/.json$//')
            echo "⚠️ 10분 이상 정지된 작업 감지: ${task_id} 복구 중..."
            python3 -c "
import json
with open('${proc_file}', 'r') as f:
    data = json.load(f)
data['status'] = 'pending'
data['retry_count'] = data.get('retry_count', 0) + 1
data['last_error'] = 'Timeout / Quota exceeded (Automatically recovered)'
with open('${proc_file}', 'w') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
" 2>/dev/null
            mv "$proc_file" "$PENDING/$filename"
            echo "🔄 작업 ${task_id} pending으로 복구 완료"
        fi
    done < <(find "$PROCESSING" -name "*.json" -not -name "._*" 2>/dev/null)

    local count=$(find "$PENDING" -name "*.json" -not -name "._*" 2>/dev/null | wc -l | tr -d ' ')

    if [ "$count" -eq 0 ]; then
        echo "📭 대기 작업 없음"
        return 1
    fi

    echo "📬 새 작업 ${count}건 발견!"
    echo ""

    # 가장 오래된 작업부터 처리
    while read -r task_file; do
        if [ ! -f "$task_file" ]; then
            continue
        fi

        filename=$(basename "$task_file")
        task_id=$(echo "$filename" | sed 's/.json$//')

        # 작업 내용 출력 (에이전트가 읽을 수 있도록)
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo "📋 작업 ID: ${task_id}"

        # JSON에서 message 필드 추출
        message=$(python3 -c "
import json, sys
try:
    with open('${task_file}', 'r') as f:
        data = json.load(f)
    print(data.get('message', ''))
except:
    print('')
" 2>/dev/null)

        echo "📩 요청: ${message}"
        echo ""

        # pending → processing 이동
        mv "$task_file" "$PROCESSING/$filename"

        # 상태 업데이트
        python3 -c "
import json
with open('${PROCESSING}/${filename}', 'r') as f:
    data = json.load(f)
data['status'] = 'processing'
with open('${PROCESSING}/${filename}', 'w') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
" 2>/dev/null

        echo "⚙️ 상태: processing으로 이동"
        echo "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
        echo ""
    done < <(ls -1t "$PENDING"/*.json 2>/dev/null | grep -v '/\._' | tail -r)

    return 0
}

# 작업 완료 기록 헬퍼 (에이전트가 결과를 기록할 때 사용)
# Usage: bash watch_queue.sh --complete <task_id> "<result_text>"
complete_task() {
    local task_id="$1"
    local result="$2"
    local task_file="${PROCESSING}/${task_id}.json"

    if [ ! -f "$task_file" ]; then
        echo "❌ 처리 중인 작업을 찾을 수 없습니다: ${task_id}"
        return 1
    fi

    python3 -c "
import json
from datetime import datetime, timezone, timedelta
KST = timezone(timedelta(hours=9))
with open('${task_file}', 'r') as f:
    data = json.load(f)
data['status'] = 'completed'
data['result'] = '''${result}'''
data['result_timestamp'] = datetime.now(KST).isoformat()
with open('${task_file}', 'w') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)
" 2>/dev/null

    # processing → completed 이동
    mv "$task_file" "${COMPLETED}/${task_id}.json"
    echo "✅ 작업 완료: ${task_id}"
}

# ── CLI 분기 ──────────────────────────────────────────────
case "${1}" in
    --complete)
        complete_task "$2" "$3"
        ;;
    --loop)
        echo "🔄 큐 감시 루프 시작 (Ctrl+C로 종료)"
        while true; do
            check_queue
            sleep 5
        done
        ;;
    *)
        check_queue
        ;;
esac
