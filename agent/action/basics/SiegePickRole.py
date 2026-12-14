"""拟真围剿选人：用 OCR 文本挑一张可编入的卡并点掉。

节点契约（``Simulated_Siege.jsonc`` 的 ``选择其他人物``）::

    "选择其他人物": {
        "recognition": {"type": "DirectHit"},
        "action": {"type": "Custom", "param": {"custom_action": "SiegePickRole"}},
        "post_delay": 800
    }

识别内容只有两类文本，靠一个 OCR 节点一次拿到（``拟真围剿_选人OCR``）：

- ``战斗参数``：每张卡都有，用它把列表切成一行一行；
- ``编队中``：这张卡的范围内出现它就跳过（既覆盖卡片上的「编队中」徽标，
  也覆盖漂浮提示「编队中已有相同构造体」，后者同样以「编队中」开头）。

为什么不放在 Pipeline 里用 And：And 的每个子识别只跑一次，且返回的框是
**并集**，条件永远绑不到"某一张卡"上。这里逐行判，天然是一卡一判。

**点一张、验一张**：OCR 认不出某张卡上的「编队中」徽标是常事（徽标压在立绘上，
立绘一亮就掉），光靠文本判定会点到已经在队伍里的卡——界面毫无变化，
下一轮又点同一张，整条任务卡死。所以每点一张就复核一次右下角按钮变成
「编入」（``编入队伍`` 节点，各语言都有 overlay），没变就换下一张。

滑动**不在这里**：本动作只判当前这一屏，候选都点不动就返回 ``success=False``，
交给 Pipeline 处理（注意：动作失败会走节点的 ``on_error``，不是继续 next）。

参数（``custom_action_param``，全部可省）::

    ocr_node      做整列 OCR 的 Pipeline 节点名，默认 拟真围剿_选人OCR
    enlist_node   复核「可编入」用的节点名，默认 编入队伍
    band_up       卡片判定范围：战斗参数 y 往上，默认 80
    band_down     卡片判定范围：战斗参数 y 往下，默认 30
    click_dx      点击点相对战斗参数文本的横向偏移，默认 -74（落在立绘上）
    click_dy      点击点相对战斗参数文本的纵向偏移，默认 -11
    max_tries     一次调用最多点几张，默认 4
    verify_tries  每点一张后复核几次，默认 2
    verify_wait   每次复核前等多久（秒），默认 0.45
"""

from __future__ import annotations

import json
import time
from typing import Any

import numpy as np
from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger
from action.basics.selection.siege_pick import PickResult, iter_cards

DEFAULT_OCR_NODE = "拟真围剿_选人OCR"
DEFAULT_ENLIST_NODE = "编入队伍"
DEFAULT_MAX_TRIES = 4
DEFAULT_VERIFY_TRIES = 2
DEFAULT_VERIFY_WAIT = 0.45


def _log():
    return get_logger(__name__)


def parse_param(raw: Any) -> dict[str, Any]:
    """``custom_action_param`` 允许缺省、写对象、或写成 JSON 字符串。

    节点没写 ``custom_action_param`` 时框架传进来的是字符串 ``"null"``，
    直接 ``json.loads`` 会得到 ``None``——旧实现就是在这里抛
    ``AttributeError: 'NoneType' object has no attribute 'get'``，
    2ms 就死掉、界面一动不动（2026-12-06 拟真围剿卡死的直接原因）。
    """
    if isinstance(raw, dict):
        return raw
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _screencap(controller) -> np.ndarray | None:
    image = controller.post_screencap().wait().get()
    return image if isinstance(image, np.ndarray) else None


class SiegePickRole(CustomAction):
    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        log = _log()
        try:
            return self._run(context, argv)
        except Exception:  # noqa: BLE001 - 动作里抛异常会被框架吞成"什么都没发生"
            log.exception("SiegePickRole: 选人动作异常，交回 Pipeline")
            return CustomAction.RunResult(success=False)

    def _run(self, context: Context, argv: CustomAction.RunArg) -> CustomAction.RunResult:
        log = _log()
        param = parse_param(argv.custom_action_param)

        ocr_node = str(param.get("ocr_node") or DEFAULT_OCR_NODE)
        enlist_node = str(param.get("enlist_node") or DEFAULT_ENLIST_NODE)
        band_up = int(param.get("band_up", 80))
        band_down = int(param.get("band_down", 30))
        click_dx = int(param.get("click_dx", -74))
        click_dy = int(param.get("click_dy", -11))
        max_tries = max(1, int(param.get("max_tries", DEFAULT_MAX_TRIES)))
        verify_tries = max(1, int(param.get("verify_tries", DEFAULT_VERIFY_TRIES)))
        verify_wait = max(0.0, float(param.get("verify_wait", DEFAULT_VERIFY_WAIT)))

        controller = context.tasker.controller
        image = _screencap(controller)
        if image is None:
            log.error("SiegePickRole: 截图不可用")
            return CustomAction.RunResult(success=False)

        detail = context.run_recognition(ocr_node, image)
        # 节点带 expected，优先用过滤后的结果；没有过滤字段时退回全量结果
        results = list(
            getattr(detail, "filtered_results", None)
            or getattr(detail, "all_results", None)
            or []
        )
        cards = iter_cards(
            results,
            band_up=band_up,
            band_down=band_down,
            click_dx=click_dx,
            click_dy=click_dy,
        )
        if not cards:
            log.info("SiegePickRole: 本屏没有可用卡片（OCR 结果 %d 条）", len(results))
            return CustomAction.RunResult(success=False)

        tried = cards[:max_tries]
        log.info(
            "SiegePickRole: 候选 %d 张 row_y=%s，本次最多试 %d 张",
            len(cards),
            [card.card.y for card in cards],
            len(tried),
        )

        for picked in tried:
            controller.post_click(picked.x, picked.y).wait()
            log.info(
                "SiegePickRole: 卡片 row_y=%d → 点击 (%d, %d)",
                picked.card.y,
                picked.x,
                picked.y,
            )
            if self._enlist_available(
                context, controller, enlist_node, verify_tries, verify_wait
            ):
                log.info("SiegePickRole: row_y=%d 已可编入", picked.card.y)
                return CustomAction.RunResult(success=True)
            log.info(
                "SiegePickRole: row_y=%d 点完没变成可编入（多半是「编队中」），换下一张",
                picked.card.y,
            )

        log.warning(
            "SiegePickRole: %d 张候选都点不动，交回 Pipeline（row_y=%s）",
            len(tried),
            [card.card.y for card in tried],
        )
        return CustomAction.RunResult(success=False)

    @staticmethod
    def _enlist_available(
        context: Context,
        controller,
        enlist_node: str,
        verify_tries: int,
        verify_wait: float,
    ) -> bool:
        """点完卡之后，右下角按钮是不是变成了「编入」(而不是「卸下」)。"""
        log = _log()
        if not enlist_node:
            return False
        for attempt in range(verify_tries):
            if verify_wait:
                time.sleep(verify_wait)
            image = _screencap(controller)
            if image is None:
                log.warning("SiegePickRole: 复核时截图不可用")
                return False
            try:
                detail = context.run_recognition(enlist_node, image)
            except Exception:  # noqa: BLE001 - 节点缺失/资源没加载时别把动作炸掉
                log.exception("SiegePickRole: 复核节点 %s 识别异常", enlist_node)
                return False
            if detail is not None and getattr(detail, "hit", False):
                return True
            log.debug(
                "SiegePickRole: 第 %d/%d 次复核还没看到「编入」",
                attempt + 1,
                verify_tries,
            )
        return False


__all__ = ["SiegePickRole", "parse_param", "PickResult"]
