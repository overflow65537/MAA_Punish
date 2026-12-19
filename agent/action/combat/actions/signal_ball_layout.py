"""信号球槽位布局：固定 8 格中心点，用于识别 box → 槽位索引（非点击、非 ROI）。"""

from __future__ import annotations

from typing import Any

SIGNAL_BALL_SLOT_COUNT = 8

# 标准布局的 8 槽中心；Pixel 识别与 TemplateMatch box 映射都用这一套为基准。
SIGNAL_BALL_SLOT_CENTERS: tuple[tuple[int, int], ...] = (
    (1220, 500),  # 1
    (1111, 500),  # 2
    (1003, 500),  # 3
    (894, 500),  # 4
    (786, 500),  # 5
    (677, 500),  # 6
    (569, 500),  # 7
    (460, 500),  # 8
)

# 异形屏避让 / 新界面：右侧 HUD 整体左移约 45px，球槽同偏移（vivo 1080×2376 实测）。
# 仅当配置没有额外自定义偏移时启用第二套候选，与标准布局同时匹配。
_AVOID_SLOT_SHIFT_X = -45
SIGNAL_BALL_SLOT_AVOID_CENTERS: tuple[tuple[int, int], ...] = tuple(
    (x + _AVOID_SLOT_SHIFT_X, y) for x, y in SIGNAL_BALL_SLOT_CENTERS
)

# Pipeline 消球1~8 的点击坐标取标准/避让两套槽位的重叠区，识别侧两套都覆盖。


def slot_index_from_box(box: Any, offset: tuple[int, int] = (0, 0)) -> int:
    """识别 box 落在哪一号槽（0~7）；无匹配或解析失败返回 -1。"""
    try:
        x, y, w, h = box
        tables = (
            (SIGNAL_BALL_SLOT_CENTERS,)
            if offset != (0, 0)
            else (SIGNAL_BALL_SLOT_CENTERS, SIGNAL_BALL_SLOT_AVOID_CENTERS)
        )
        for centers in tables:
            for idx, (pos_x, pos_y) in enumerate(centers):
                px, py = pos_x + offset[0], pos_y + offset[1]
                if x <= px <= x + w and y <= py <= y + h:
                    return idx
        return -1
    except (TypeError, ValueError):
        return -1
