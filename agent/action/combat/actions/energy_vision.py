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

# 能量条 ROI（管线坐标）：x 10~260、y 50~80
_ROI_X0, _ROI_X1 = 10, 260
_ROI_Y0, _ROI_Y1 = 50, 80
_BAR_X0, _BAR_LEN = 15, 243
ENERGY_MAX = 120


def energy_bar_value(image, *, offset: int = 0) -> int:
    """读取必杀能量条数值（0~120）。

    收紧阈值（H 85~130、S≥150、V≥180）以避开背景蓝色污染；
    形态切换后（潜梦）该条会被权杖条替代，读数不可信——调用方需按形态判别。

    :param offset: 左上 HUD 横向偏移（异形屏避让/新界面下整条右移，如 +45）
    """
    if image is None:
        return 0
    hsv = bgr_to_hsv(image)
    if hsv.ndim != 3 or hsv.shape[2] != 3 or hsv.size == 0:
        return 0
    x0, x1 = _ROI_X0 + offset, _ROI_X1 + offset
    left, right_bound = max(0, x0), min(hsv.shape[1], x1)
    roi = hsv[_ROI_Y0:_ROI_Y1, left:right_bound]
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
    right = int(cols.max()) + left
    value = int(round((right - (_BAR_X0 + offset)) / _BAR_LEN * ENERGY_MAX))
    return max(0, min(ENERGY_MAX, value))
