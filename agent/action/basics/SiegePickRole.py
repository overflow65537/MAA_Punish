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

滑动**不在这里**：本动作只判当前这一屏，找不到就返回 ``success=False``，
由 Pipeline 的 ``拟真围剿_滑动选人`` 节点负责上滑，再回到 ``作战界面`` 重试。

参数（``custom_action_param``，全部可省）::

    ocr_node     做全量 OCR 的 Pipeline 节点名，默认 拟真围剿_选人OCR
    band_up      卡片判定范围：战斗参数 y 往上，默认 80
    band_down    卡片判定范围：战斗参数 y 往下，默认 30
    click_dx     点击点相对战斗参数文本的横向偏移，默认 -74（落在立绘上）
    click_dy     点击点相对战斗参数文本的纵向偏移，默认 -11
"""

from __future__ import annotations

import json

import numpy as np
from maa.context import Context
from maa.custom_action import CustomAction

from action.basics.selection.logging_util import get_logger
from action.basics.selection.siege_pick import pick_card_by_text


def _log():
    return get_logger(__name__)


class SiegePickRole(CustomAction):
    def run(
        self, context: Context, argv: CustomAction.RunArg
    ) -> CustomAction.RunResult:
        log = _log()
        param = json.loads(argv.custom_action_param or "{}")

        ocr_node = str(param.get("ocr_node", "拟真围剿_选人OCR"))
        band_up = int(param.get("band_up", 80))
        band_down = int(param.get("band_down", 30))
        click_dx = int(param.get("click_dx", -74))
        click_dy = int(param.get("click_dy", -11))

        controller = context.tasker.controller
        image = controller.post_screencap().wait().get()
        if not isinstance(image, np.ndarray):
            log.error(f"SiegePickRole: 截图不可用 (type={type(image)})")
            return CustomAction.RunResult(success=False)

        detail = context.run_recognition(ocr_node, image)
        # 节点带 expected，优先用过滤后的结果；没有过滤字段时退回全量结果
        results = list(
            getattr(detail, "filtered_results", None)
            or getattr(detail, "all_results", None)
            or []
        )
        picked = pick_card_by_text(
            results,
            band_up=band_up,
            band_down=band_down,
            click_dx=click_dx,
            click_dy=click_dy,
        )

        if picked is None:
            log.info("SiegePickRole: 本屏没有可用卡片（OCR 结果 %d 条）", len(results))
            return CustomAction.RunResult(success=False)

        log.info(
            "SiegePickRole: 卡片 row_y=%d → 点击 (%d, %d)",
            picked.card.y,
            picked.x,
            picked.y,
        )
        controller.post_click(picked.x, picked.y).wait()
        return CustomAction.RunResult(success=True)
