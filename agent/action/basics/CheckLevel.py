"""读个人主页上的等级 / 勋阶，写进 ``UID信息``。

**分工**：导航（进/出个人主页）全在 ``UID.jsonc`` 的等级模块链里；本动作只在人已经
站在个人主页上时被调用，做且只做：

1. 取一次屏；
2. 按两个识别节点各跑一次 ``run_recognition``，拿 OCR 文本；
3. 写 ``UID信息.attach`` 的 ``level`` / ``rank``，不碰 ``uid`` / ``cache_prefix``。

等级 / 勋阶读不到写 null（它们是采集项，由 ``MainStoryQualified`` 决定是否合格），
写入失败才返回 ``success=False``。这个模块只有自动主线入口接。
"""

from __future__ import annotations

from typing import Any

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger
from action.basics.uid_module import UID_DATA_NODE, publish_level
from maa.context import Context
from maa.custom_action import CustomAction

# 低代码侧的识别节点（定义在 resource/base/pipeline/UID.jsonc）。
LEVEL_NODE = "个人主页_读等级"
RANK_NODE = "个人主页_读勋阶"


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _read_text(context: Context, image: Any, node: str) -> str:
    """对一个低代码 OCR 节点跑一次识别，取最可信的文本；没命中返回空串。

    直接取 ``hit`` / ``best_result`` / ``text``：三者分别是 ``RecognitionDetail``
    的必填字段和 ``OCRResult`` 的字段。节点要是被改成非 OCR，这里就该当场抛错，
    而不是用 ``getattr`` 静默返回空串——那会把配置错误报成"等级读不到"。
    """
    reco = context.run_recognition(node, image)
    if reco is None or not reco.hit:
        return ""
    best = reco.best_result
    return best.text.strip() if best is not None else ""


def _parse_level(raw: str) -> int | None:
    """等级：取文本里的第一段数字；没有数字就是 None（采集项，不参与判定）。"""
    digits = "".join(ch for ch in str(raw or "") if ch.isdigit())
    return int(digits) if digits else None


def _parse_rank(raw: str) -> str | None:
    """勋阶：去空白后非空即为有效。"""
    return "".join(str(raw or "").split()) or None


class CheckLevel(CustomAction):
    """读等级 / 勋阶 → 写 ``UID信息.attach.level/rank``。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = _log()
        image = context.tasker.controller.post_screencap().wait().get()
        level = _parse_level(_read_text(context, image, LEVEL_NODE))
        rank = _parse_rank(_read_text(context, image, RANK_NODE))

        if not publish_level(context.tasker.resource, level=level, rank=rank):
            log.error("检查等级: 写 %s 失败", UID_DATA_NODE)
            return CustomAction.RunResult(success=False)

        log.info("检查等级: 等级 %s / 勋阶 %s 已写入 %s", level, rank, UID_DATA_NODE)
        return CustomAction.RunResult(success=True)
