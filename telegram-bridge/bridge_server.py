#!/usr/bin/env python3
"""
🌉 Telegram → Antigravity IDE Bridge Server

텔레그램 메시지를 파일 기반 큐로 변환하여 Antigravity IDE 에이전트가
작업을 수행할 수 있도록 하는 브리지 서버.

기능:
  - 텔레그램 long-polling으로 메시지 수신
  - chat_id 기반 인증 (허용된 사용자만)
  - 파일 큐 시스템 (pending → processing → completed)
  - 완료된 작업 결과를 텔레그램으로 회신
  - /start, /status, /tasks, /cancel 커맨드 지원

Usage:
  python bridge_server.py              # 서버 시작
  python bridge_server.py --setup      # 봇 토큰 설정 가이드
"""
import asyncio
import json
import os
import sys
import time
import glob
import signal
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

# ── 로깅 설정 ──────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("bridge")

# ── 경로 설정 ──────────────────────────────────────────────
HERE = Path(__file__).resolve().parent
CONFIG_PATH = HERE / "config.json"
KST = timezone(timedelta(hours=9))


# ══════════════════════════════════════════════════════════════
#  Config
# ══════════════════════════════════════════════════════════════
def load_config() -> dict:
    """config.json 로드. 없으면 안내 출력 후 종료."""
    if not CONFIG_PATH.exists():
        print_setup_guide()
        sys.exit(1)
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    if not cfg.get("TELEGRAM_BOT_TOKEN"):
        print("❌ TELEGRAM_BOT_TOKEN이 비어있습니다.")
        print_setup_guide()
        sys.exit(1)
    if not cfg.get("ALLOWED_CHAT_IDS"):
        print("❌ ALLOWED_CHAT_IDS가 비어있습니다.")
        print_setup_guide()
        sys.exit(1)
    return cfg


def print_setup_guide():
    """봇 토큰 설정 안내 출력."""
    guide = """
╔══════════════════════════════════════════════════════════════╗
║  🤖 Antigravity IDE 텔레그램 봇 설정 가이드                    ║
╠══════════════════════════════════════════════════════════════╣
║                                                              ║
║  1. 텔레그램에서 @BotFather 검색 → /newbot 입력               ║
║  2. 봇 이름 설정 (예: "Antigravity Agent")                    ║
║  3. 봇 핸들 설정 (예: "antigravity_agent_bot")               ║
║  4. 받은 토큰을 config.json에 입력:                           ║
║     "TELEGRAM_BOT_TOKEN": "<토큰>"                           ║
║                                                              ║
║  5. 새 봇에게 /start 메시지 전송                               ║
║  6. 브라우저에서 아래 URL 열기:                                ║
║     https://api.telegram.org/bot<토큰>/getUpdates            ║
║  7. chat.id 숫자를 config.json에 입력:                        ║
║     "ALLOWED_CHAT_IDS": ["<chat_id>"]                        ║
║                                                              ║
║  8. python bridge_server.py 실행!                            ║
║                                                              ║
╚══════════════════════════════════════════════════════════════╝
"""
    print(guide)


# ══════════════════════════════════════════════════════════════
#  Queue Manager
# ══════════════════════════════════════════════════════════════
class QueueManager:
    """파일 기반 작업 큐 관리자."""

    def __init__(self, queue_dir: str):
        self.base = Path(queue_dir)
        self.pending = self.base / "pending"
        self.processing = self.base / "processing"
        self.completed = self.base / "completed"

        # 디렉토리 자동 생성
        for d in (self.pending, self.processing, self.completed):
            d.mkdir(parents=True, exist_ok=True)

    def create_task(self, chat_id: str, message: str, msg_id: int, username: str = "") -> dict:
        """새 작업을 pending 큐에 생성."""
        now = datetime.now(KST)
        task_id = f"{int(now.timestamp())}_{msg_id}"
        task = {
            "id": task_id,
            "chat_id": str(chat_id),
            "username": username,
            "message": message,
            "timestamp": now.isoformat(),
            "status": "pending",
            "result": None,
            "result_timestamp": None,
        }
        filepath = self.pending / f"{task_id}.json"
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(task, f, ensure_ascii=False, indent=2)
        log.info(f"📥 새 작업 생성: {task_id} — {message[:50]}...")
        return task

    def get_pending_tasks(self) -> list[dict]:
        """대기 중인 작업 목록 반환."""
        tasks = []
        for fp in sorted(self.pending.glob("*.json")):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    tasks.append(json.load(f))
            except Exception:
                pass
        return tasks

    def get_processing_tasks(self) -> list[dict]:
        """처리 중인 작업 목록 반환."""
        tasks = []
        for fp in sorted(self.processing.glob("*.json")):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    tasks.append(json.load(f))
            except Exception:
                pass
        return tasks

    def get_completed_tasks(self, limit: int = 5) -> list[dict]:
        """최근 완료 작업 반환."""
        files = sorted(self.completed.glob("*.json"), reverse=True)
        tasks = []
        for fp in files[:limit]:
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    tasks.append(json.load(f))
            except Exception:
                pass
        return tasks

    def check_completed(self) -> list[dict]:
        """completed 디렉토리에서 아직 텔레그램 회신 안 된 작업 찾기."""
        results = []
        for fp in self.completed.glob("*.json"):
            try:
                with open(fp, "r", encoding="utf-8") as f:
                    task = json.load(f)
                if task.get("status") == "completed" and not task.get("notified"):
                    results.append((task, fp))
            except Exception:
                pass
        return results

    def mark_notified(self, filepath: Path, task: dict):
        """텔레그램 회신 완료 표시."""
        task["notified"] = True
        task["notified_at"] = datetime.now(KST).isoformat()
        with open(filepath, "w", encoding="utf-8") as f:
            json.dump(task, f, ensure_ascii=False, indent=2)

    def cancel_task(self, task_id: str) -> bool:
        """pending 작업 취소."""
        fp = self.pending / f"{task_id}.json"
        if fp.exists():
            fp.unlink()
            log.info(f"🗑️ 작업 취소: {task_id}")
            return True
        return False

    def get_stuck_tasks(self, timeout_sec: int = 600) -> list[dict]:
        """stuck 상태(처리 시작 후 timeout 이상 지남)인 작업 목록."""
        stuck = []
        now = time.time()
        for fp in sorted(self.processing.glob("*.json")):
            try:
                mtime = fp.stat().st_mtime
                if now - mtime > timeout_sec:
                    with open(fp, "r", encoding="utf-8") as f:
                        stuck.append(json.load(f))
            except Exception:
                pass
        return stuck

    def retry_task(self, task_id: str) -> dict:
        """처리 중이거나 대기 중인 작업을 강제로 pending으로 리셋."""
        fp = self.processing / f"{task_id}.json"
        if not fp.exists():
            fp = self.pending / f"{task_id}.json"
            if not fp.exists():
                return None

        try:
            with open(fp, "r", encoding="utf-8") as f:
                task = json.load(f)
            
            task["status"] = "pending"
            task["retry_count"] = task.get("retry_count", 0) + 1
            task["last_error"] = "Manual retry triggered via Telegram"
            
            pending_fp = self.pending / f"{task_id}.json"
            with open(pending_fp, "w", encoding="utf-8") as f:
                json.dump(task, f, ensure_ascii=False, indent=2)
            
            if fp != pending_fp:
                fp.unlink()
                
            log.info(f"🔄 작업 재시도 설정: {task_id} (retry: {task['retry_count']})")
            return task
        except Exception as e:
            log.error(f"retry_task 에러 [{task_id}]: {e}")
            return None

    def count_all(self) -> dict:
        """전체 큐 상태 카운트."""
        stuck_count = 0
        now = time.time()
        for fp in self.processing.glob("*.json"):
            try:
                if now - fp.stat().st_mtime > 600:
                    stuck_count += 1
            except Exception:
                pass
        return {
            "pending": len(list(self.pending.glob("*.json"))),
            "processing": len(list(self.processing.glob("*.json"))),
            "completed": len(list(self.completed.glob("*.json"))),
            "stuck": stuck_count,
        }


# ══════════════════════════════════════════════════════════════
#  Telegram Bot
# ══════════════════════════════════════════════════════════════
try:
    from telegram import Update, BotCommand
    from telegram.ext import (
        Application,
        CommandHandler,
        MessageHandler,
        ContextTypes,
        filters,
    )
except ImportError:
    print("❌ python-telegram-bot 설치가 필요합니다:")
    print("   pip install 'python-telegram-bot>=21.0'")
    sys.exit(1)


class AntigravityBridge:
    """텔레그램 ↔ Antigravity IDE 브리지."""

    def __init__(self, config: dict):
        self.config = config
        self.token = config["TELEGRAM_BOT_TOKEN"]
        self.allowed_ids = set(str(cid) for cid in config["ALLOWED_CHAT_IDS"])
        self.queue = QueueManager(config.get("QUEUE_DIR", "./queue"))
        self.max_len = config.get("MAX_RESPONSE_LENGTH", 4000)
        self.app = None

    def is_authorized(self, chat_id) -> bool:
        """chat_id 검증."""
        return str(chat_id) in self.allowed_ids

    async def safe_reply(self, message, text: str, use_markdown: bool = True):
        """Markdown 파싱 실패 시 plain text로 폴백."""
        if use_markdown:
            try:
                return await message.reply_text(text, parse_mode="Markdown")
            except Exception:
                pass
        return await message.reply_text(text)

    # ── 커맨드 핸들러 ─────────────────────────────────────

    async def cmd_start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """봇 시작 메시지."""
        if not self.is_authorized(update.effective_chat.id):
            await update.message.reply_text("⛔ 권한이 없습니다.")
            return

        welcome = (
            "🚀 *Antigravity IDE Bridge* 연결 완료!\n\n"
            "이 봇을 통해 Antigravity IDE 에이전트에게 작업을 요청할 수 있습니다.\n\n"
            "📋 *사용법*\n"
            "• 메시지를 보내면 에이전트 작업 큐에 등록됩니다\n"
            "• 에이전트가 작업을 완료하면 결과를 여기로 보내드립니다\n\n"
            "⚡ *명령어*\n"
            "/status — 큐 상태 확인\n"
            "/tasks — 대기 중인 작업 목록\n"
            "/recent — 최근 완료 작업\n"
            "/cancel — 대기 중인 작업 취소\n"
            "/retry — 멈춘 작업 재시도\n"
            "/help — 도움말"
        )
        await self.safe_reply(update.message, welcome)

    async def cmd_status(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """큐 상태 표시."""
        if not self.is_authorized(update.effective_chat.id):
            return

        counts = self.queue.count_all()
        stuck_str = f" (⚠️ 정지 {counts['stuck']}건)" if counts.get("stuck", 0) > 0 else ""
        status = (
            "📊 *Antigravity IDE Bridge 상태*\n\n"
            f"⏳ 대기: {counts['pending']}건\n"
            f"⚙️ 처리중: {counts['processing']}건{stuck_str}\n"
            f"✅ 완료: {counts['completed']}건\n\n"
            f"🕐 현재 시간: {datetime.now(KST).strftime('%Y-%m-%d %H:%M:%S')}"
        )
        await self.safe_reply(update.message, status)

    async def cmd_tasks(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """현재 작업 목록."""
        if not self.is_authorized(update.effective_chat.id):
            return

        pending = self.queue.get_pending_tasks()
        processing = self.queue.get_processing_tasks()

        if not pending and not processing:
            await update.message.reply_text("📭 현재 대기 중이거나 처리 중인 작업이 없습니다.")
            return

        lines = ["📋 *현재 작업 목록*\n"]
        now = time.time()

        if processing:
            lines.append("*⚙️ 처리 중:*")
            for t in processing:
                is_stuck = False
                retry_str = f" [재시도 {t.get('retry_count', 0)}회]" if t.get('retry_count', 0) > 0 else ""
                
                fp = self.queue.processing / f"{t['id']}.json"
                try:
                    if now - fp.stat().st_mtime > 600:
                        is_stuck = True
                except Exception:
                    pass
                    
                stuck_str = " ⚠️ *정지됨 (10분 초과)*" if is_stuck else ""
                msg_preview = t["message"][:60] + ("..." if len(t["message"]) > 60 else "")
                lines.append(f"  • `{t['id']}` — {msg_preview}{retry_str}{stuck_str}")
            lines.append("")

        if pending:
            lines.append("*⏳ 대기 중:*")
            for t in pending:
                retry_str = f" [재시도 {t.get('retry_count', 0)}회]" if t.get('retry_count', 0) > 0 else ""
                msg_preview = t["message"][:60] + ("..." if len(t["message"]) > 60 else "")
                lines.append(f"  • `{t['id']}` — {msg_preview}{retry_str}")

        await self.safe_reply(update.message, "\n".join(lines))

    async def cmd_recent(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """최근 완료 작업."""
        if not self.is_authorized(update.effective_chat.id):
            return

        completed = self.queue.get_completed_tasks(limit=5)
        if not completed:
            await update.message.reply_text("📭 완료된 작업이 아직 없습니다.")
            return

        lines = ["✅ *최근 완료 작업 (최대 5건)*\n"]
        for t in completed:
            msg_preview = t["message"][:40] + ("..." if len(t["message"]) > 40 else "")
            result_preview = ""
            if t.get("result"):
                result_preview = t["result"][:80] + ("..." if len(t["result"]) > 80 else "")
            lines.append(f"• `{t['id']}`")
            lines.append(f"  📩 요청: {msg_preview}")
            if result_preview:
                lines.append(f"  📤 결과: {result_preview}")
            lines.append("")

        await self.safe_reply(update.message, "\n".join(lines))

    async def cmd_cancel(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """대기 중인 작업 취소."""
        if not self.is_authorized(update.effective_chat.id):
            return

        args = context.args
        if not args:
            pending = self.queue.get_pending_tasks()
            if not pending:
                await update.message.reply_text("📭 취소할 대기 작업이 없습니다.")
                return
            lines = ["🗑️ 취소할 작업 ID를 입력하세요:\n`/cancel <task_id>`\n"]
            for t in pending:
                msg_preview = t["message"][:50] + ("..." if len(t["message"]) > 50 else "")
                lines.append(f"• `{t['id']}` — {msg_preview}")
            await self.safe_reply(update.message, "\n".join(lines))
            return

        task_id = args[0]
        if self.queue.cancel_task(task_id):
            await self.safe_reply(update.message, f"✅ 작업 [{task_id}] 취소됨", use_markdown=False)
        else:
            await self.safe_reply(update.message, f"❌ 작업 [{task_id}]을(를) 찾을 수 없거나 이미 처리 중입니다.", use_markdown=False)

    async def cmd_retry(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """작업 재시도."""
        if not self.is_authorized(update.effective_chat.id):
            return

        args = context.args
        if not args:
            processing = self.queue.get_processing_tasks()
            stuck = self.queue.get_stuck_tasks()
            
            if not processing:
                await update.message.reply_text("📭 재시도할 처리 중인 작업이 없습니다.")
                return
                
            lines = ["🔄 재시도할 작업 ID를 입력하세요:\n`/retry <task_id>`\n"]
            for t in processing:
                is_stuck = t in stuck
                stuck_str = " ⚠️ *정지됨*" if is_stuck else ""
                retry_str = f" [재시도 {t.get('retry_count', 0)}회]" if t.get('retry_count', 0) > 0 else ""
                msg_preview = t["message"][:50] + ("..." if len(t["message"]) > 50 else "")
                lines.append(f"• `{t['id']}` — {msg_preview}{retry_str}{stuck_str}")
            await self.safe_reply(update.message, "\n".join(lines))
            return

        task_id = args[0]
        task = self.queue.retry_task(task_id)
        if task:
            await self.safe_reply(
                update.message, 
                f"✅ 작업 [{task_id}] 재시도 설정 완료!\n"
                f"대기 큐로 복구되었습니다. (재시도 횟수: {task['retry_count']}회)", 
                use_markdown=False
            )
        else:
            await self.safe_reply(
                update.message, 
                f"❌ 작업 [{task_id}]을(를) 찾을 수 없습니다.", 
                use_markdown=False
            )

    async def cmd_help(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """도움말."""
        if not self.is_authorized(update.effective_chat.id):
            return

        help_text = (
            "🌉 *Antigravity IDE Bridge 도움말*\n\n"
            "*사용법:*\n"
            "텍스트 메시지를 보내면 Antigravity IDE 에이전트의\n"
            "작업 큐에 등록됩니다. 에이전트가 작업을 완료하면\n"
            "결과 요약 리포트가 이 채팅으로 전송됩니다.\n\n"
            "*예시 메시지:*\n"
            "• \"프로젝트 구조 분석해줘\"\n"
            "• \"README.md 업데이트 해줘\"\n"
            "• \"git log 최근 10개 보여줘\"\n"
            "• \"테스트 코드 작성해줘\"\n\n"
            "*명령어:*\n"
            "/start — 시작\n"
            "/status — 큐 상태 확인\n"
            "/tasks — 현재 작업 목록\n"
            "/recent — 최근 완료 작업\n"
            "/cancel <id> — 작업 취소\n"
            "/retry <id> — 작업 재시도\n"
            "/help — 이 도움말"
        )
        await self.safe_reply(update.message, help_text)

    # ── 일반 메시지 핸들러 ────────────────────────────────

    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """일반 텍스트 메시지 → 작업 큐 등록."""
        chat_id = update.effective_chat.id

        if not self.is_authorized(chat_id):
            await update.message.reply_text(
                f"⛔ 권한이 없습니다.\n"
                f"당신의 chat_id: {chat_id}\n"
                f"config.json의 ALLOWED_CHAT_IDS에 추가하세요."
            )
            log.warning(f"⛔ 미인가 접근 시도: chat_id={chat_id}")
            return

        text = update.message.text
        if not text or not text.strip():
            return

        username = update.effective_user.username or update.effective_user.first_name or ""
        task = self.queue.create_task(
            chat_id=str(chat_id),
            message=text.strip(),
            msg_id=update.message.message_id,
            username=username,
        )

        counts = self.queue.count_all()
        reply = (
            f"✅ 작업이 큐에 등록되었습니다!\n\n"
            f"📋 ID: `{task['id']}`\n"
            f"📩 요청: {text[:100]}{'...' if len(text) > 100 else ''}\n\n"
            f"⏳ 큐 대기: {counts['pending']}건 | ⚙️ 처리중: {counts['processing']}건\n\n"
            f"Antigravity IDE 에이전트가 곧 작업을 시작합니다. "
            f"완료되면 결과를 보내드립니다. 🚀"
        )
        await self.safe_reply(update.message, reply)

    # ── 완료 작업 회신 루프 ───────────────────────────────

    async def poll_completed(self, app: Application):
        """주기적으로 completed 큐를 확인하고 텔레그램으로 회신."""
        while True:
            try:
                results = self.queue.check_completed()
                for task, filepath in results:
                    chat_id = int(task["chat_id"])
                    result_text = task.get("result", "")
                    if not result_text:
                        result_text = "(결과 없음)"

                    # 너무 긴 결과는 잘라서 보내기
                    if len(result_text) > self.max_len:
                        result_text = result_text[: self.max_len] + "\n\n... (결과가 잘렸습니다)"

                    msg_preview = task["message"][:80] + ("..." if len(task["message"]) > 80 else "")
                    report = (
                        f"📤 *작업 완료 리포트*\n\n"
                        f"📋 ID: `{task['id']}`\n"
                        f"📩 요청: {msg_preview}\n"
                        f"🕐 완료: {task.get('result_timestamp', 'N/A')}\n\n"
                        f"━━━━━━━━━━━━━━━━━━━━━━\n"
                        f"{result_text}"
                    )

                    try:
                        await app.bot.send_message(
                            chat_id=chat_id,
                            text=report,
                            parse_mode="Markdown",
                        )
                        self.queue.mark_notified(filepath, task)
                        log.info(f"📤 결과 회신 완료: {task['id']}")
                    except Exception as e:
                        # Markdown 파싱 실패 시 plain text로 재시도
                        try:
                            await app.bot.send_message(
                                chat_id=chat_id,
                                text=report,
                            )
                            self.queue.mark_notified(filepath, task)
                            log.info(f"📤 결과 회신 완료 (plain): {task['id']}")
                        except Exception as e2:
                            log.error(f"❌ 회신 실패: {task['id']} — {e2}")

            except Exception as e:
                log.error(f"poll_completed 에러: {e}")

            await asyncio.sleep(self.config.get("POLL_INTERVAL", 2))

    # ── 메인 실행 ────────────────────────────────────────

    async def post_init(self, app: Application):
        """봇 초기화 후 커맨드 메뉴 설정 + 회신 루프 시작."""
        commands = [
            BotCommand("start", "봇 시작"),
            BotCommand("status", "큐 상태 확인"),
            BotCommand("tasks", "현재 작업 목록"),
            BotCommand("recent", "최근 완료 작업"),
            BotCommand("cancel", "작업 취소"),
            BotCommand("retry", "멈춘 작업 재시도"),
            BotCommand("help", "도움말"),
        ]
        await app.bot.set_my_commands(commands)

        # 완료 작업 회신 백그라운드 루프
        asyncio.create_task(self.poll_completed(app))

        bot_info = await app.bot.get_me()
        log.info(f"🤖 봇 시작: @{bot_info.username} ({bot_info.first_name})")
        log.info(f"🔐 허용된 chat_id: {self.allowed_ids}")
        log.info(f"📂 큐 디렉토리: {self.queue.base.resolve()}")
        log.info("🌉 Antigravity IDE Bridge 가동 중...")

    def run(self):
        """봇 시작."""
        app = (
            Application.builder()
            .token(self.token)
            .post_init(self.post_init)
            .build()
        )

        # 커맨드 핸들러
        app.add_handler(CommandHandler("start", self.cmd_start))
        app.add_handler(CommandHandler("status", self.cmd_status))
        app.add_handler(CommandHandler("tasks", self.cmd_tasks))
        app.add_handler(CommandHandler("recent", self.cmd_recent))
        app.add_handler(CommandHandler("cancel", self.cmd_cancel))
        app.add_handler(CommandHandler("retry", self.cmd_retry))
        app.add_handler(CommandHandler("help", self.cmd_help))

        # 일반 메시지 핸들러
        app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_message))

        log.info("🚀 브리지 서버 시작 중...")
        app.run_polling(drop_pending_updates=True)


# ══════════════════════════════════════════════════════════════
#  CLI
# ══════════════════════════════════════════════════════════════
def main():
    if "--setup" in sys.argv or "--help" in sys.argv:
        print_setup_guide()
        return

    config = load_config()
    bridge = AntigravityBridge(config)
    bridge.run()


if __name__ == "__main__":
    main()
