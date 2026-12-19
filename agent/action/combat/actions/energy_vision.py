"""必杀能量条数值化（通用感知层，numpy 版，零 opencv 依赖）。

2026-12-05 真机标定：左上血条下方的蓝色条是必杀能量条，
从左往右填充，满格对应 120 点能量；未满时颜色暗淡，需收紧 HSV 阈值。

坐标基于 1280×720 管线画面（窗口 1283×720，含 3px 边框偏移已按经验值取整）。
"""

from __future__ import annotations

from typing import Any

import numpy as np

from action.combat.actions.signal_ball_vision import bgr_to_hsv

__all__ = ["energy_bar_value", "ENERGY_MAX"]

# 能量条 ROI（管线坐标）：右缘扩到 360，同时覆盖标准布局与异形屏避让布局
_ROI_X0, _ROI_X1 = 10, 360
_ROI_Y0, _ROI_Y1 = 50, 80
_BAR_X0, _BAR_LEN = 15, 243
_AVOID_X_OFFSET = 45
# 标准布局填充起点约 15~29；避让布局整条右移 45 后起点 >=60
_AVOID_LEFT_THRESHOLD = 50
ENERGY_MAX = 120


def energy_bar_value(image) -> int:
    """读取必杀能量条数值（0~120）。

    收紧阈值（H 85~130、S≥150、V≥180）以避开背景蓝色污染；
    形态切换后（潜梦）该条会被权杖条替代，读数不可信——调用方需按形态判别。
    """
    if image is None:
        return 0
    hsv = bgr_to_hsv(image)
    if hsv.ndim != 3 or hsv.shape[2] != 3 or hsv.size == 0:
        return 0
    roi = hsv[_ROI_Y0:_ROI_Y1, _ROI_X0:_ROI_X1]
    if roi.size == 0:
        return 0
    mask = (
        (roi[:, :, 0] >= 85)
        & (roi[:, :, 0] <= 130)
        & (roi[:, :, 1] >= 150)
        & (roi[:, :, 2] >= 180)
    )
    cols = np.nonzero(mask.sum(axis=0))[0]
    if not len(cols):
        return 0
    left = int(cols.min()) + _ROI_X0
    right = int(cols.max()) + _ROI_X0
    offset = _AVOID_X_OFFSET if left >= _AVOID_LEFT_THRESHOLD else 0
    value = int(round((right - (_BAR_X0 + offset)) / _BAR_LEN * ENERGY_MAX))
    return max(0, min(ENERGY_MAX, value))
