# Copyright (c) 2024-2025 MAA_Punish
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

"""
MAA_Punish
MAA_Punish 战斗框架对用户播报
作者:overflow65537
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from maa.context import Context

logger = logging.getLogger(__name__)

# 运行时用 override_pipeline 现造的播报节点（DirectHit），不需要预先写进 pipeline 文件。
# 与 action/basics/Notice.py 走同一条焦点消息通道。
NOTIFY_NODE = "custom通知"


def notify(context: Context, message: str) -> None:
    """往消息区推一条提示；任何失败都只记日志，绝不让战斗流程中断。

    只走 focus 通道（与 Notice / RedmeeCode / ReadRoiZone 的播报一致）：宿主会把
    agent 里 INFO 级的 logging 记录也桥接进日志面板，同一句话再 ``logger.info``
    一遍，用户就会看到两张一模一样的卡。
    """
    try:
        context.override_pipeline(
            {NOTIFY_NODE: {"focus": {"Node.Recognition.Succeeded": message}}}
        )
        runner = getattr(context, "run_task", None)
        if runner is not None:
            runner(NOTIFY_NODE)
    except Exception:  # noqa: BLE001 - 播报失败不该影响战斗
        logger.debug("播报失败: %s", message, exc_info=True)
