"""把主界面 And 识别里的 UID 写入 ``UID信息``。

节点契约（``UID.jsonc`` 的 ``检查UID``）::

    "检查UID": {
        "max_hit": 1,
        "recognition": {
            "type": "And",
            "param": {"all_of": ["主界面_战斗节点", "主界面_读UID"], "box_index": 1}
        },
        "action": {"type": "Custom", "param": {"custom_action": "WriteUID"}}
    }

**分工**：识别（主界面战斗节点 + 主界面_读UID only_rec）全在 pipeline，``max_hit: 1``
让每个任务现场读一次；本动作只做低代码做不到的部分——从识别详情里取 OCR 文本、
校验 UID、派生前缀、写入 ``UID信息`` 的 ``uid`` / ``cache_prefix``。不点击、不导航。
失败返回 ``success=False``，节点的 ``on_error`` 走 ``检查UID_失败`` → ``PostStop``。
"""

from __future__ import annotations

from typing import Any

from action.basics.selection.action_guard import guarded
from action.basics.selection.logging_util import get_logger
from action.basics.uid_identity import (
    IdentityError,
    derive_prefix,
    hardware_id,
    load_or_create_salt,
    normalize_uid,
)
from action.basics.uid_module import UID_DATA_NODE, publish_uid
from maa.context import Context
from maa.custom_action import CustomAction


def _log():
    """惰性取文件 logger（模块导入时不建文件，单测里退化成普通 logger）。"""
    return get_logger(__name__)


def _collect_texts(detail: Any) -> list[str]:
    """递归收集 And 识别详情里所有 OCR 文本块。"""
    if detail is None:
        return []
    texts: list[str] = []
    best = getattr(detail, "best_result", None)
    if hasattr(best, "text"):
        texts.append(str(getattr(best, "text", "") or ""))
    for item in getattr(detail, "all_results", None) or []:
        if hasattr(item, "text"):
            texts.append(str(getattr(item, "text", "") or ""))
    for sub in getattr(best, "sub_results", None) or []:
        texts.extend(_collect_texts(sub))
    return texts


def _extract_uid(texts: list[str]) -> str:
    for text in texts:
        try:
            return normalize_uid(text)
        except IdentityError:
            continue
    return ""


class WriteUID(CustomAction):
    """主界面 OCR 文本 → 校验 UID → 写 ``UID信息``（uid / cache_prefix）。"""

    @guarded
    def run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = _log()
        uid = _extract_uid(_collect_texts(getattr(argv, "reco_detail", None)))
        if not uid:
            log.error("写入UID: 当前识别结果里没有合法指挥官 ID")
            return CustomAction.RunResult(success=False)

        try:
            prefix = derive_prefix(
                uid,
                load_or_create_salt(),
                hardware_id(context.tasker.controller),
            )
        except IdentityError as exc:
            log.error("写入UID: %s", exc)
            return CustomAction.RunResult(success=False)

        if not publish_uid(context.tasker.resource, uid=uid, cache_prefix=prefix):
            log.error("写入UID: 写 %s 失败", UID_DATA_NODE)
            return CustomAction.RunResult(success=False)

        log.info(
            "写入UID: 主界面读到 UID %s（前缀 %s）已写入 %s",
            uid,
            prefix,
            UID_DATA_NODE,
        )
        return CustomAction.RunResult(success=True)
