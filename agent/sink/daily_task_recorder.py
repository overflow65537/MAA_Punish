"""记录各任务完成时间戳与游戏日（按每日 05:00 刷新），并追踪是否处于全流程模式。"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from logger_component import LoggerComponent
from maa.event_sink import NotificationType
from maa.tasker import Tasker, TaskerEventSink

logger_component = LoggerComponent(__name__)
logger = logger_component.logger

RESET_HOUR = 5
RECORD_FILE = Path(__file__).resolve().parents[2] / "config" / "daily_task_records.json"
IGNORED_ENTRIES = {"MaaTaskerPostStop", ""}

# 会话级标记：只有从「启动」开始跑的全流程队列才为 True；手动单跑某任务时为 False（不跳过）
_is_batch_mode: bool = False


def get_game_day(now: datetime | None = None) -> str:
    """按每日 05:00 刷新计算所属游戏日（YYYY-MM-DD）。"""
    t = now or datetime.now()
    return (t - timedelta(hours=RESET_HOUR)).strftime("%Y-%m-%d")


def is_batch_mode() -> bool:
    return _is_batch_mode


def should_skip_task(task_name: str) -> bool:
    """判断在当前全流程模式下，某任务今天是否已成功完成、应当跳过。"""
    if not _is_batch_mode or not task_name:
        return False
    if not RECORD_FILE.exists():
        return False
    try:
        data = json.loads(RECORD_FILE.read_text(encoding="utf-8"))
        tasks = data.get("tasks", {}) if isinstance(data, dict) else {}
        rec = tasks.get(task_name)
        if not isinstance(rec, dict):
            return False
        return rec.get("last_succeeded_game_day") == get_game_day()
    except Exception:
        return False


class DailyTaskRecorder(TaskerEventSink):
    """监听 Tasker 任务起止事件，维护全流程模式标记并写入完成时间戳。"""

    def on_tasker_task(
        self,
        tasker: Tasker,
        noti_type: NotificationType,
        detail: TaskerEventSink.TaskerTaskDetail,
    ):
        global _is_batch_mode
        entry = getattr(detail, "entry", "") or ""

        if noti_type == NotificationType.Starting:
            if entry == "启动":
                _is_batch_mode = True
                logger.info("[DailyTaskRecorder] 检测到「启动」，已开启全流程自动跳过模式")
            elif entry == "MaaTaskerPostStop":
                _is_batch_mode = False
                logger.debug("[DailyTaskRecorder] 收到 PostStop，已退出全流程模式")
            return

        if noti_type not in (NotificationType.Succeeded, NotificationType.Failed):
            return

        if entry == "关闭":
            _is_batch_mode = False

        if entry in IGNORED_ENTRIES:
            return

        try:
            now = datetime.now()
            ts_str = now.strftime("%Y-%m-%d %H:%M:%S")
            game_day = get_game_day(now)
            status = "Succeeded" if noti_type == NotificationType.Succeeded else "Failed"

            data: dict = {"reset_hour": RESET_HOUR, "tasks": {}}
            if RECORD_FILE.exists():
                try:
                    loaded = json.loads(RECORD_FILE.read_text(encoding="utf-8"))
                    if isinstance(loaded, dict):
                        data.update(loaded)
                        if not isinstance(data.get("tasks"), dict):
                            data["tasks"] = {}
                except Exception:
                    pass

            record = data["tasks"].get(entry, {})
            if not isinstance(record, dict):
                record = {}

            record["last_status"] = status
            record["last_run_at"] = ts_str
            record["last_game_day"] = game_day
            if status == "Succeeded":
                record["last_succeeded_at"] = ts_str
                record["last_succeeded_game_day"] = game_day

            data["tasks"][entry] = record
            data["updated_at"] = ts_str

            RECORD_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp_file = RECORD_FILE.with_suffix(".json.tmp")
            tmp_file.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp_file, RECORD_FILE)
            logger.info(f"[DailyTaskRecorder] 已记录任务 {entry}: {status} @ {ts_str} (游戏日 {game_day})")
        except Exception as e:
            logger.warning(f"[DailyTaskRecorder] 记录任务 {entry} 失败（已忽略，不影响运行）: {e}")
