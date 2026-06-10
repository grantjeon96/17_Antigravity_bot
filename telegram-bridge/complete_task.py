#!/usr/bin/env python3
"""
🔧 complete_task.py — 작업 완료 처리 헬퍼

Antigravity IDE 에이전트가 작업을 완료한 후 결과를 기록하고
큐를 processing → completed로 이동시킵니다.

Usage:
    python complete_task.py <task_id> "<result_text>"
    python complete_task.py <task_id> --file result.txt

이 스크립트가 실행되면:
1. processing/<task_id>.json의 상태를 'completed'로 변경
2. result 필드에 결과 텍스트 기록
3. 파일을 completed/ 디렉토리로 이동
4. bridge_server가 이를 감지하고 텔레그램으로 회신
"""
import json
import os
import sys
import shutil
from datetime import datetime, timezone, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUEUE_DIR = HERE / "queue"
PROCESSING = QUEUE_DIR / "processing"
COMPLETED = QUEUE_DIR / "completed"
KST = timezone(timedelta(hours=9))


def complete(task_id: str, result: str) -> bool:
    """작업을 완료 처리."""
    task_file = PROCESSING / f"{task_id}.json"

    if not task_file.exists():
        # pending에 있을 수도 있음
        pending_file = QUEUE_DIR / "pending" / f"{task_id}.json"
        if pending_file.exists():
            print(f"⚠️ 작업이 아직 pending 상태입니다. processing으로 먼저 이동합니다.")
            shutil.move(str(pending_file), str(task_file))
        else:
            print(f"❌ 작업을 찾을 수 없습니다: {task_id}")
            print(f"   확인 경로: {task_file}")
            return False

    # JSON 읽기
    with open(task_file, "r", encoding="utf-8") as f:
        task = json.load(f)

    # 상태 업데이트
    task["status"] = "completed"
    task["result"] = result
    task["result_timestamp"] = datetime.now(KST).isoformat()

    # completed 디렉토리에 저장
    COMPLETED.mkdir(parents=True, exist_ok=True)
    completed_file = COMPLETED / f"{task_id}.json"

    with open(completed_file, "w", encoding="utf-8") as f:
        json.dump(task, f, ensure_ascii=False, indent=2)

    # processing에서 삭제
    task_file.unlink()

    print(f"✅ 작업 완료: {task_id}")
    print(f"📩 원래 요청: {task['message'][:80]}...")
    print(f"📤 결과 길이: {len(result)}자")
    print(f"📂 저장: {completed_file}")
    return True


def main():
    if len(sys.argv) < 3:
        print("사용법: python complete_task.py <task_id> <result_text>")
        print("        python complete_task.py <task_id> --file <result_file>")
        sys.exit(1)

    task_id = sys.argv[1]

    if sys.argv[2] == "--file":
        if len(sys.argv) < 4:
            print("❌ 결과 파일 경로를 지정하세요.")
            sys.exit(1)
        with open(sys.argv[3], "r", encoding="utf-8") as f:
            result = f.read()
    else:
        result = " ".join(sys.argv[2:])

    success = complete(task_id, result)
    sys.exit(0 if success else 1)


if __name__ == "__main__":
    main()
