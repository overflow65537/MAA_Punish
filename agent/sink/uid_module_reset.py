"""手动停止后清理 UID / 等级模块的数据。

``检查UID`` / ``检查等级`` 都用节点级 ``max_hit: 1``，不再在 resource 级关闭自己，
正常队列结束不需要复位入口。这里只在 ``MaaTaskerPostStop`` 时清空 ``UID信息``
（uid / cache_prefix / level / rank），让下一次运行重新读一次。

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
    """收到 MaaTaskerPostStop 就清空 UID / 等级模块的数据。"""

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
        logger.debug("收到 PostStop，UID / 等级模块数据已清空（下次运行重新读）")
