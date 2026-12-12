"""队列结束时复位 UID 模块：清空数据、重新打开入口。

模块的"这次运行已经读过"状态记在两处：``UID信息`` 的 attach（数据）和
``检查UID`` 的 ``enabled``（开关）。两者都只跨"本轮队列"，队列结束
（``MaaTaskerPostStop``）就复位，下次运行重新读 UID，避免把上次的账号带进来。

写法参照 ``agent/sink/resolution_check.py``（同样靠识别
``NotificationType.Starting`` 里的 ``detail.entry`` 判断事件）。
"""

from __future__ import annotations

from action.basics.uid_module import reset
from logger_component import LoggerComponent
from maa.event_sink import NotificationType
from maa.tasker import Tasker, TaskerEventSink

logger_component = LoggerComponent(__name__)
logger = logger_component.logger


class UidModuleReset(TaskerEventSink):
    """收到 MaaTaskerPostStop 就把 UID 模块复位。"""

    def on_tasker_task(
        self,
        tasker: Tasker,
        noti_type: NotificationType,
        detail: TaskerEventSink.TaskerTaskDetail,
    ):
        if noti_type != NotificationType.Starting:
            return

        if detail.entry != "MaaTaskerPostStop":
            return

        reset(tasker.resource)
        logger.debug("队列结束，UID 模块已复位（数据清空、入口重新打开）")
