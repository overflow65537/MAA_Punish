"""检测异常 UI 偏移：任务开始时检查主界面，命中后提示用户。

每个任务启动时先识别 ``主界面_战斗节点``；命中后用同一张截图再识别
``异形屏警告``。第二次识别无论是否命中，本次任务流都不再识别
``主界面_战斗节点``。任务流边界沿用 ``sink/uid_module_reset.py`` 的空闲间隔
判定：任务结束时记时间，下一个任务开始时间隔超过阈值视为新的任务流。

拆成两个 sink 是因为 TaskerEventSink 只收 Tasker.Task.*，拿不到 Context；
``run_recognition`` 是 Context 的方法。TaskerEventSink 在任务开始时记下
待检查的 task_id，ContextEventSink 在该任务的第一个
Node.PipelineNode.Starting 到达时拿到当前任务的 Context 执行识别。
"""

from __future__ import annotations

import os
import time
from typing import Any

from logger_component import LoggerComponent
from maa.context import Context, ContextEventSink
from maa.event_sink import NotificationType
from maa.tasker import Tasker, TaskerEventSink
from sink.uid_module_reset import IDLE_RESET_SECONDS, POST_STOP_ENTRY

logger_component = LoggerComponent(__name__)
logger = logger_component.logger

# 仅在 MaaFwApp 的任务流里启用；客户端通过 PI 协议注入 PI_CLIENT_NAME。
TARGET_CLIENT_NAME = "MaaFwApp"
MAIN_BATTLE_NODE = "主界面_战斗节点"
OFFSET_WARNING_NODE = "异形屏警告"
FOCUS_NODE = "UI偏移严重警告"
FOCUS_MESSAGE = "$focus.严重UI偏移"


class UiOffsetWarningState:
    """跨两个 sink 共享的任务流状态与检查逻辑。"""

    def __init__(self, client_name: str | None = None) -> None:
        if client_name is None:
            client_name = os.environ.get("PI_CLIENT_NAME", "")
        self._enabled = client_name == TARGET_CLIENT_NAME
        self._last_task_end: float | None = None
        # 本次任务流是否已经做过第二次识别（不论命中与否）。
        self._flow_done = False
        self._pending_task_id: int | None = None
        self._checking = False
        if not self._enabled:
            logger.debug(
                "UI偏移检查未启用：当前 UI 为 %r，仅 %s 启用",
                client_name or "<未设置>",
                TARGET_CLIENT_NAME,
            )

    def on_tasker_task(self, noti_type: NotificationType, detail: Any) -> None:
        if not self._enabled:
            return

        if noti_type in (NotificationType.Succeeded, NotificationType.Failed):
            self._last_task_end = time.monotonic()
            self._pending_task_id = None
            return

        if noti_type != NotificationType.Starting:
            return

        entry = getattr(detail, "entry", "")
        now = time.monotonic()
        if entry == POST_STOP_ENTRY:
            self._last_task_end = None
            self._flow_done = False
            self._pending_task_id = None
            return

        gap = None if self._last_task_end is None else now - self._last_task_end
        if gap is None or gap >= IDLE_RESET_SECONDS:
            self._flow_done = False
        self._last_task_end = None
        self._pending_task_id = None if self._flow_done else getattr(detail, "task_id", None)

    def needs_context_check(self, msg: str, task_id: Any) -> bool:
        """是否值得为该 Context 事件创建 Context（其余事件直接忽略）。"""
        return (
            self._enabled
            and not self._checking
            and not self._flow_done
            and self._pending_task_id is not None
            and task_id == self._pending_task_id
            and msg == "Node.PipelineNode.Starting"
        )

    def on_context_pipeline_node(
        self, context: Context, noti_type: NotificationType, detail: Any
    ) -> None:
        if not self._enabled:
            return
        if noti_type != NotificationType.Starting:
            return
        if self._checking or self._pending_task_id is None:
            return
        if getattr(detail, "task_id", None) != self._pending_task_id:
            return

        # 不管这次识别结果如何，本任务的检查机会都只用这一次；
        # 主界面未命中时保留 _flow_done=False，下一任务再试。
        self._pending_task_id = None
        if self._flow_done:
            return

        self._checking = True
        try:
            image = context.tasker.controller.post_screencap().wait().get()
            if image is None:
                logger.warning("UI偏移检查：截图失败，稍后重试")
                return

            main = context.run_recognition(MAIN_BATTLE_NODE, image)
            if main is None or not main.hit:
                logger.debug("UI偏移检查：主界面_战斗节点未命中")
                return

            logger.debug("UI偏移检查：主界面_战斗节点命中，继续识别异形屏警告")
            warning = context.run_recognition(OFFSET_WARNING_NODE, image)
            # 第二次识别（异形屏警告）后，本次任务流不再识别主界面_战斗节点。
            self._flow_done = True
            if warning is None or not warning.hit:
                logger.debug("UI偏移检查：异形屏警告未命中，本次任务流不再检查")
                return

            logger.warning("检测到巨大的 UI 偏移，任务继续执行但可能出现异常")
            self._send_focus(context, image)
        except Exception:
            logger.exception("UI偏移检查执行失败")
        finally:
            self._checking = False

    @staticmethod
    def _send_focus(context: Context, image: Any) -> None:
        context.override_pipeline(
            {
                FOCUS_NODE: {
                    "focus": {"Node.Recognition.Succeeded": FOCUS_MESSAGE}
                }
            }
        )
        context.run_recognition(FOCUS_NODE, image)


_default_state: UiOffsetWarningState | None = None


def _shared_state() -> UiOffsetWarningState:
    global _default_state
    if _default_state is None:
        _default_state = UiOffsetWarningState()
    return _default_state


class UiOffsetWarningTaskerSink(TaskerEventSink):
    def __init__(self, state: UiOffsetWarningState | None = None) -> None:
        super().__init__()
        self._state = state if state is not None else _shared_state()

    def on_tasker_task(
        self,
        tasker: Tasker,
        noti_type: NotificationType,
        detail: TaskerEventSink.TaskerTaskDetail,
    ):
        self._state.on_tasker_task(noti_type, detail)


class UiOffsetWarningContextSink(ContextEventSink):
    def __init__(self, state: UiOffsetWarningState | None = None) -> None:
        super().__init__()
        self._state = state if state is not None else _shared_state()

    def on_node_pipeline_node(
        self,
        context: Context,
        noti_type: NotificationType,
        detail: ContextEventSink.NodePipelineNodeDetail,
    ):
        self._state.on_context_pipeline_node(context, noti_type, detail)

    def _on_raw_notification(self, handle, msg: str, details: dict[str, Any]) -> None:
        # Python 版 ContextEventSink 构造 Context 时会取一次 tasker；
        # 只在真正要检查任务时走完整分发，避免给每个节点事件加一次往返。
        if not self._state.needs_context_check(msg, details.get("task_id")):
            return
        super()._on_raw_notification(handle, msg, details)
