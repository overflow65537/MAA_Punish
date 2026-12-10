"""队列结束时清空 UID 会话。

会话只跨"本轮队列"，不跨"下次运行"：队列结束（``MaaTaskerPostStop``）就清掉，
下次运行重新读 UID，避免把上次的账号带到这次。

写法参照 ``agent/sink/resolution_check.py``（同样靠识别
``NotificationType.Starting`` 里的 ``detail.entry`` 判断事件）。
"""

from __future__ import annotations

from action.basics.uid_session import clear_session
from logger_component import LoggerComponent
from maa.event_sink import NotificationType
from maa.tasker import Tasker, TaskerEventSink

logger_component = LoggerComponent(__name__)
logger = logger_component.logger


class UidSessionReset(TaskerEventSink):
    """收到 MaaTaskerPostStop 就清空 UID 会话。"""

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

        clear_session()
        logger.debug("队列结束，已清空 UID 会话")
