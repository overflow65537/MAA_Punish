"""霁梦专属视觉判据（角色层）。

2026-12-05 真机标定（1280×720 窗口 + MAA Win32），详见
docs/霁梦角色逻辑改造.md 与 docs/战双战斗机制调研.md §18。

本文件只放**角色特有知识**：
- 形态映射（全蓝=潜梦 / 含红黄=常态）——映射表由角色注入通用判定框架
- 白球指示灯计数（霁梦独有资源）

通用机制（能量条数值化、形态判定框架）在 actions/energy_vision.py
与 actions/form_vision.py。
"""

from __future__ import annotations

from action.combat.actions.signal_ball_vision import bgr_to_hsv

__all__ = [
    "FORM_P1",
    "FORM_P2",
    "LIMPIDITY_FORM_MAP",
    "detect_form",
    "white_ball_count",
]

FORM_P1 = "P1"
FORM_P2 = "P2"

# 形态判定映射（角色知识）：通用框架按此表判定
LIMPIDITY_FORM_MAP: dict[str, str] = {
    "all_blue": FORM_P2,        # 全蓝 = 潜梦形态（官方：一段大后红黄一比一转蓝）
    "any_red_yellow": FORM_P1,  # 含红/黄 = 常态形态
}

# 白球指示灯 ROI：2 号球上方一排白色四叶飞镖圆图标（镜刃球在更右侧的 1 号位）
_WHITE_ROI_X0, _WHITE_ROI_X1 = 995, 1205
_WHITE_ROI_Y0, _WHITE_ROI_Y1 = 430, 468


def detect_form(ball_sequence) -> str | None:
    """霁梦形态判定（全蓝=潜梦 / 含红黄=常态）。"""
    from action.combat.actions.form_vision import detect_form as _detect

    return _detect(ball_sequence, LIMPIDITY_FORM_MAP)


def white_ball_count(image, hsv=None) -> int:
    """白球指示灯计数（0~4，numpy 版 HSV）。

    2 号球上方一排白色圆图标，每颗白球点亮一个；
    实测最多显示 3 颗（实际 4 颗时第 4 颗可能不亮），故判定要配合
    「点镜刃球后是否清零」双重确认。

    :param hsv: 可选**已算好**的 HSV 帧（帧级缓存用），不传才自行转换。
    """
    if image is None and hsv is None:
        return 0
    hsv = bgr_to_hsv(image) if hsv is None else hsv
    if hsv.size == 0:
        return 0
    roi = hsv[_WHITE_ROI_Y0:_WHITE_ROI_Y1, _WHITE_ROI_X0:_WHITE_ROI_X1]
    if roi.size == 0:
        return 0
    mask = (roi[:, :, 1] <= 90) & (roi[:, :, 2] >= 190)
    cols = mask.sum(axis=0)
    runs: list[list[int]] = []
    start = None
    for x, v in enumerate(cols):
        if v >= 4 and start is None:
            start = x
        elif v < 4 and start is not None:
            runs.append([start, x])
            start = None
    if start is not None:
        runs.append([start, len(cols)])
    merged: list[list[int]] = []
    for a, b in runs:
        if merged and a - merged[-1][1] <= 20:
            merged[-1][1] = b
        else:
            merged.append([a, b])
    return min(4, len(merged))
