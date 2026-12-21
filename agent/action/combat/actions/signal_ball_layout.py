"""信号球槽位布局：固定 8 格中心点，用于识别 box → 槽位索引（非点击、非 ROI）。

2026-12-19 按 debug/combat_frames/combat_20261219_142510 的 95 帧 1280×720 原图重新标定：
槽心 x=1206→606（间距 ≈86px，原 1220→460 / 108.5px 为旧版 UI 坐标），y=507；
每格下方 11×10 白底数字标签位于 y=534~543、中心 x 与槽心相同，用作槽位是否存在的判据。
"""

from __future__ import annotations

from typing import Any

SIGNAL_BALL_SLOT_COUNT = 8

# 与 1280×720 实机画面（7 周年主界面适配后）逐槽标定一致。
SIGNAL_BALL_SLOT_CENTERS: tuple[tuple[int, int], ...] = (
    (1206, 507),  # 1
    (1120, 507),  # 2
    (1035, 507),  # 3
    (949, 507),  # 4
    (862, 507),  # 5
    (776, 507),  # 6
    (691, 507),  # 7
    (606, 507),  # 8
)

# 槽位数字标签（11×10 白底黑字方块）的垂直中心；标签 x 中心与槽心一致。
SIGNAL_BALL_LABEL_Y = 539


def slot_index_from_box(box: Any) -> int:
    """识别 box 落在哪一号槽（0~7）；无匹配或解析失败返回 -1。"""
    try:
        x, y, w, h = box
        for idx, (pos_x, pos_y) in enumerate(SIGNAL_BALL_SLOT_CENTERS):
            if x <= pos_x <= x + w and y <= pos_y <= y + h:
                return idx
        return -1
    except (TypeError, ValueError):
        return -1
