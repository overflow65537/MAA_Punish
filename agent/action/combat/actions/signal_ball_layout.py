"""信号球槽位几何：由 Pipeline「信号球区位置」的 ROI 推导 8 个槽心。

ROI 是整排球槽取样圆的外接带，不是某一颗球的取样窗口。八槽等距直线排列：
由带宽和带高先求单窗半径、最右槽心和节距，再向左逐槽取整。避让布局不再有
第二套槽心表，统一由校准偏移后的有效 ROI 计算。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

SIGNAL_BALL_SLOT_COUNT = 8
SIGNAL_BALL_ROI_NODE = "信号球区位置"


@dataclass(frozen=True)
class SignalBallSlots:
    """一帧球栏的槽位几何。槽号 0 为屏幕最右，与决策层一致。"""

    bounds: tuple[int, int, int, int]
    centers: tuple[tuple[int, int], ...]
    radius: int


def slots_from_roi(
    roi: Any, count: int = SIGNAL_BALL_SLOT_COUNT
) -> SignalBallSlots:
    """从整排取样带 ROI（MaaFramework ``Rect`` 或四元组）推导等距槽心与圆窗半径。

    ROI 高 h 给出单槽窗口直径，宽 w 覆盖最左窗左缘到最右窗右缘。
    例如标准布局 ``[436, 476, 809, 49]`` 推出半径 24、
    节距 760/7≈108.57，取整后槽心与旧手工表逐槽一致。
    """
    if count <= 0:
        raise ValueError(f"无效槽数: {count}")
    try:
        if isinstance(roi, (str, bytes)):
            raise ValueError
        # Rect 可迭代但没有 __len__，直接解包四个分量，不依赖 len()。
        x, y, w, h = (round(float(v)) for v in roi)
    except (TypeError, ValueError, OverflowError):
        raise ValueError(f"无效信号球 ROI: {roi!r}") from None
    if w <= 0 or h <= 0:
        raise ValueError(f"无效信号球 ROI: {roi!r}")

    radius = (h - 1) // 2
    span = w - 1 - 2 * radius
    if radius <= 0 or (count > 1 and span <= 0):
        raise ValueError(f"信号球 ROI 容不下 {count} 个槽: {roi!r}")

    right_cx = x + w - 1 - radius
    cy = y + radius
    pitch = span / (count - 1) if count > 1 else 0.0
    centers = tuple((round(right_cx - idx * pitch), cy) for idx in range(count))
    return SignalBallSlots(bounds=(x, y, w, h), centers=centers, radius=radius)


def slot_index_from_box(box: Any, slots: SignalBallSlots) -> int:
    """识别 box 落在哪一号槽（0~7）；无匹配或解析失败返回 -1。"""
    try:
        x, y, w, h = box
        for idx, (px, py) in enumerate(slots.centers):
            if x <= px <= x + w and y <= py <= y + h:
                return idx
        return -1
    except (TypeError, ValueError):
        return -1
