"""必杀能量条数值化（消费 MaaFramework HSV ColorMatch 的命中框）。

ROI 与 HSV 阈值都在 Pipeline 节点「必杀能量条_数值」里配置，由 MaaFramework
用 OpenCV HSV（H 0~179、S/V 0~255）判色并给出命中像素的外接框。
本模块只做「命中框右缘 → 0~120 能量」的换算，不再对原始截图做像素扫描。

坐标基于 1280×720 管线画面（窗口 1283×720，含 3px 边框偏移已按经验值取整）。
"""

from __future__ import annotations

from typing import Any

__all__ = ["ENERGY_BAR_NODE", "ENERGY_MAX", "energy_bar_value"]

ENERGY_BAR_NODE = "必杀能量条_数值"
# ColorMatch 命中框给出填充段的左右缘；能量值由右缘相对条起点的位置换算。
_BAR_X0, _BAR_LEN = 15, 243
_AVOID_X_OFFSET = 45
# 标准布局填充起点约 15~29；避让布局整条右移 45 后起点 >=60
_AVOID_LEFT_THRESHOLD = 50
ENERGY_MAX = 120


def energy_bar_value(result: Any) -> int:
    """把「必杀能量条_数值」的识别结果换算成 0~120 能量。

    形态切换后（潜梦）该条会被权杖条替代，读数不可信——调用方需按形态判别。
    未命中或结果缺框时返回 0。
    """
    if result is None or not getattr(result, "hit", False):
        return 0
    best = getattr(result, "best_result", None)
    box = getattr(best, "box", None) if best is not None else None
    if box is None:
        return 0
    try:
        left = int(box[0])
        right = left + int(box[2]) - 1
    except (TypeError, ValueError, IndexError):
        return 0
    if right < left:
        return 0
    offset = _AVOID_X_OFFSET if left >= _AVOID_LEFT_THRESHOLD else 0
    value = round((right - (_BAR_X0 + offset)) / _BAR_LEN * ENERGY_MAX)
    return max(0, min(ENERGY_MAX, value))
