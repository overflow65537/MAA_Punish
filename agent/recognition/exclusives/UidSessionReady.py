"""会话就绪识别器：本轮队列已读到 UID 则命中。

用途：``UID.jsonc`` 链首分流——会话命中就跳过「进个人主页」导航链，
直接走注入节点；未命中则让链的下一个候选（个人主页入口）接管。

只读会话，不注入、不导航。硬件码来自 controller，与 CheckUID 的会话判断同源。
"""

from __future__ import annotations

from typing import Any

from action.basics.uid_identity import IdentityError, hardware_id
from action.basics.uid_session import get_session
from logger_component import LoggerComponent
from maa.context import Context
from maa.custom_recognition import CustomRecognition

logger = LoggerComponent(__name__).logger


class UidSessionReady(CustomRecognition):
    """会话已有前缀且硬件码一致 → 命中；否则不命中。"""

    def analyze(
        self, context: Context, argv: CustomRecognition.AnalyzeArg
    ) -> Any:
        try:
            current_hw = hardware_id(context.tasker.controller)
        except IdentityError:
            return None

        session = get_session()
        if session.has_prefix() and session.hardware_id == current_hw:
            logger.debug("[UidSessionReady] 会话就绪，跳过导航")
            return CustomRecognition.AnalyzeResult(
                box=(0, 0, 100, 100), detail={"reason": "session_ready"}
            )
        return None
