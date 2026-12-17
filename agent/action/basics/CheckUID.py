"""主界面 UID 模块识别：在主界面读指挥官 ID 并写入 ``UID信息``。

节点契约（``UID.jsonc`` 的 ``检查UID``）::

    "检查UID": {
        "max_hit": 1,
        "recognition": {"type": "Custom", "param": {"custom_recognition": "CheckUID"}}
    }

行为：

1. 先认 ``主界面_战斗节点``（与 ``检查主界面`` 同一套：右侧战斗色块 + OCR「战斗」），
   不在主界面直接未命中——不读 ID、不写入、不报错；
2. 在主界面才 OCR ``主界面_读UID``（only_rec），取灰色 ID 行文字；
3. 校验 UID、派生前缀，写 ``UID信息.attach`` 的 ``uid`` / ``cache_prefix``；
4. 主界面读不到合法 UID / 派生或写入失败：记录错误并 ``post_stop``，硬报错停下。
"""

from __future__ import annotations

from typing import Any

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
from maa.custom_recognition import CustomRecognition

MAIN_SCREEN_NODE = "主界面_战斗节点"
MAIN_UID_OCR_NODE = "主界面_读UID"
# CustomRecognition 回调要求 box 非空才算命中；本节点无动作，不需要实际点击。
HIT_BOX = (0, 0, 1, 1)


def _log():
    return get_logger(__name__)


def _ocr_texts(reco: Any) -> list[str]:
    """取一次 OCR 的所有文本块，best_result 优先（主界面 ID 通常只有一个块）。"""
    if reco is None:
        return []
    texts: list[str] = []
    best = getattr(reco, "best_result", None)
    if best is not None:
        texts.append(str(getattr(best, "text", "") or ""))
    results = (
        getattr(reco, "all_results", None)
        or getattr(reco, "filtered_results", None)
        or []
    )
    texts.extend(str(getattr(item, "text", "") or "") for item in results)
    return texts


def _extract_uid(texts: list[str]) -> str:
    for text in texts:
        try:
            return normalize_uid(text)
        except IdentityError:
            continue
    return ""


class CheckUID(CustomRecognition):
    """主界面（必须命中 主界面_战斗节点）→ OCR 主界面 ID → 写 UID信息。"""

    def analyze(
        self,
        context: Context,
        argv: CustomRecognition.AnalyzeArg,
    ) -> CustomRecognition.AnalyzeResult | None:
        log = _log()
        main_screen = context.run_recognition(MAIN_SCREEN_NODE, argv.image)
        if main_screen is None or not main_screen.hit:
            return None

        reco = context.run_recognition(MAIN_UID_OCR_NODE, argv.image)
        uid = _extract_uid(_ocr_texts(reco))
        if not uid:
            log.error("检查UID: 主界面没有读到合法指挥官 ID")
            context.tasker.post_stop()
            return None

        try:
            prefix = derive_prefix(
                uid,
                load_or_create_salt(),
                hardware_id(context.tasker.controller),
            )
        except IdentityError as exc:
            log.error("检查UID: %s", exc)
            context.tasker.post_stop()
            return None

        if not publish_uid(context.tasker.resource, uid=uid, cache_prefix=prefix):
            log.error("检查UID: 写 %s 失败", UID_DATA_NODE)
            context.tasker.post_stop()
            return None

        log.info(
            "检查UID: 主界面读到 UID %s（前缀 %s）已写入 %s",
            uid,
            prefix,
            UID_DATA_NODE,
        )
        return CustomRecognition.AnalyzeResult(
            box=HIT_BOX,
            detail={"reason": "uid_written"},
        )
