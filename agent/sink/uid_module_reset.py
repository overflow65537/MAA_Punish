"""任务流开始时复位 UID 和初始黑卡：清空数据、重新打开入口。

UID 使用 ``UID信息`` 的 attach（数据）和 ``检查UID`` 的 enabled（开关）。
黑卡的初值和开关都在 ``记录初始黑卡``。这些状态只在本轮任务流内保留。

框架只有单个任务的 Tasker.Task.Starting/Succeeded/Failed 事件，没有
"任务队列开始/结束"事件；正常跑完整轮队列也不会产生 ``MaaTaskerPostStop``
（那是显式停止才会出现的任务入口）。所以按任务之间的空闲间隔判断任务流边界，
不依赖任务流第一项是什么：

- 任务结束（Succeeded/Failed）时记录结束时间；下一个任务开始时，如果距上一个
  任务结束超过 ``IDLE_RESET_SECONDS``，视为新一轮任务流开始并复位；
- 任务流内相邻任务由前端立即连续发起（历史日志里最大间隔 67ms），
  跨任务流最小间隔 6s，取 2s 作为阈值；
- sink 注册后看到的第一个任务也按新一轮处理（agent 重连时资源里可能
  残留着上一轮关掉的入口）。

写法参照 ``agent/sink/resolution_check.py``（同样靠识别
``NotificationType.Starting`` 里的 ``detail.entry`` 判断事件）。
"""

from __future__ import annotations

import time

from action.basics.Notice import reset_black_card
from action.basics.uid_module import reset
from logger_component import LoggerComponent
from maa.event_sink import NotificationType
from maa.tasker import Tasker, TaskerEventSink

logger_component = LoggerComponent(__name__)
logger = logger_component.logger

POST_STOP_ENTRY = "MaaTaskerPostStop"
# 任务流内相邻任务的发起间隔远小于此值（日志实测最大 67ms），
# 跨任务流的最小间隔为 6s。
IDLE_RESET_SECONDS = 2.0


class UidModuleReset(TaskerEventSink):
    """新一轮任务流开始 / 收到 MaaTaskerPostStop 时复位跨任务数据。"""

    def __init__(self) -> None:
        super().__init__()
        self._last_task_end: float | None = None

    def on_tasker_task(
        self,
        tasker: Tasker,
        noti_type: NotificationType,
        detail: TaskerEventSink.TaskerTaskDetail,
    ):
        if noti_type in (NotificationType.Succeeded, NotificationType.Failed):
            self._last_task_end = time.monotonic()
            return

        if noti_type != NotificationType.Starting:
            return

        entry = detail.entry
        now = time.monotonic()

        if entry == POST_STOP_ENTRY:
            self._last_task_end = None
            reset(tasker.resource)
            reset_black_card(tasker.resource)
            logger.debug("收到 PostStop，UID 和初始黑卡已复位")
            return

        gap = None if self._last_task_end is None else now - self._last_task_end
        if gap is None or gap >= IDLE_RESET_SECONDS:
            reset(tasker.resource)
            reset_black_card(tasker.resource)
            logger.debug(
                "新一轮任务流开始（entry=%s，距上一任务结束 %s），"
                "UID 和初始黑卡已复位",
                entry,
                "无上一任务" if gap is None else f"{gap:.2f}s",
            )
        self._last_task_end = None
