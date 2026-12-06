"""霁梦专属视觉判据与键位表（角色层）。

2026-12-05 真机标定（1280×720 窗口 + MAA Win32），详见
docs/霁梦角色逻辑改造.md 与 docs/战双战斗机制调研.md §18。

本文件只放**角色特有知识**：
- 形态映射（全蓝=潜梦 / 含红黄=常态）——映射表由角色注入通用判定框架
- 形态专属键位表（P1/P2 普攻键位置不同）
- 白球指示灯计数（霁梦独有资源）

通用机制（能量条数值化、形态判定框架）在 actions/energy_vision.py
与 actions/form_vision.py。
"""

from __future__ import annotations

from typing import Any

import numpy as np

from action.combat.actions.signal_ball_vision import bgr_to_hsv


__all__ = [
    "LIMPIDITY_FORM_MAP",
    "FORM_P1",
    "FORM_P2",
    "detect_form",
    "white_ball_count",
    "ult2_energy_ready",
    "white_balls_from_lamp_hits",
    "ULT_ARC_NODE",
    "ULT2_INNER_NODE",
    "WHITE_LAMP_NODES",
]

FORM_P1 = "P1"
FORM_P2 = "P2"

# 形态判定映射（角色知识）：通用框架按此表判定
LIMPIDITY_FORM_MAP: dict[str, str] = {
    "all_blue": FORM_P2,        # 全蓝 = 潜梦形态（官方：一段大后红黄一比一转蓝）
    "any_red_yellow": FORM_P1,  # 含红/黄 = 常态形态
}

# 形态专属键位（管线坐标 1280×720）

# 白球指示灯 ROI：镜刃球上方一排白色四叶飞镖圆图标
_WHITE_ROI_X0, _WHITE_ROI_X1 = 995, 1205
_WHITE_ROI_Y0, _WHITE_ROI_Y1 = 430, 468

# 流影值条 ROI：雪花键+齿轮+横条组件（读数底噪约 52%，仅作相对参考）
_FLOW_ROI_X0, _FLOW_ROI_X1 = 530, 700
_FLOW_ROI_Y0, _FLOW_ROI_Y1 = 606, 636


def detect_form(ball_sequence) -> str | None:
    """霁梦形态判定（全蓝=潜梦 / 含红黄=常态）。"""
    from action.combat.actions.form_vision import detect_form as _detect

    return _detect(ball_sequence, LIMPIDITY_FORM_MAP)


# P2 必杀键中心（放大图标定：裁剪区 x840-960/y555-675 的中心）
_ULT2_CENTER = (900, 615)
# 二段大能量判据（2026-12-05 标定）：
# 能量满时长按普攻后，大圆键**内圈变蓝色亮底**（蓝像素 48%、V均值156），
# 外圈青蓝弧整圈亮起（37%）；能量不足时内圈暗（4%、V86）、外圈只亮 1/4（9%）。
_ULT2_FILL_MIN = 0.25  # 内圈蓝像素占比阈值（满 48% / 不足 4%）


def white_ball_count(image) -> int:
    """白球指示灯计数（0~4，numpy 版 HSV）。

    镜刃球上方一排白色圆图标，每颗白球点亮一个；
    实测最多显示 3 颗（实际 4 颗时第 4 颗可能不亮），故判定要配合
    「点镜刃球后是否清零」双重确认。
    """
    if image is None:
        return 0
    hsv = bgr_to_hsv(image)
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


def ult2_energy_ready(image) -> bool:
    """二段大「镜映新生」所需的必杀能量是否满（霁梦专属判据，numpy 版 HSV）。

    左上能量条读数在 P2 下会**卡住不刷新**（实测二段大后仍显示 57），
    因此改用大招键的视觉状态：能量满时键**内圈亮蓝底 + 外圈青蓝弧整圈亮**。
    """
    if image is None or not hasattr(image, "shape"):
        return False
    hsv = bgr_to_hsv(image)
    if hsv.size == 0:
        return False
    cx, cy = _ULT2_CENTER
    x0, x1 = max(0, cx - 40), min(hsv.shape[1], cx + 40)
    y0, y1 = max(0, cy - 40), min(hsv.shape[0], cy + 40)
    if x1 - x0 < 80 or y1 - y0 < 80:
        return False
    patch = hsv[y0:y1, x0:x1]
    yy, xx = np.mgrid[0:patch.shape[0], 0:patch.shape[1]]
    dx = xx - (cx - x0)
    dy = yy - (cy - y0)
    rr = np.sqrt(dx**2 + dy**2)
    inner = (rr >= 15) & (rr <= 30)
    if not inner.any():
        return False
    h_, s_, v_ = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
    blue_fill = inner & (h_ >= 90) & (h_ <= 130) & (s_ >= 50) & (v_ >= 80)
    ratio = float(blue_fill.sum()) / float(inner.sum())
    return ratio >= _ULT2_FILL_MIN


def white_balls_from_lamp_hits(hits: int) -> int:
    """白球指示灯计数：4 个逐灯节点命中数（0~4，超出按 4 计）。

    逐灯节点「霁梦_白球灯1~4」（等距 52px 窗口，白色 S≤90 V≥190），
    hit 数 = 亮灯数；实测最多显示 3 颗（实际 4 颗时第 4 颗可能不亮），
    判定配合「点镜刃球后是否清零」双重确认。
    """
    return min(4, max(0, int(hits)))


# 节点版判据：hit 即达标（count 门槛已写在节点参数里）
#   「霁梦_必杀键弧」count=74（原环形占比 1% × 环面积 7351 换算）
#   「霁梦_大招内圈蓝底」count=300（原内圈占比 25% × 环面积 2121 换算，
#     矩形 roi 含非环区，真机标定后微调）
ULT_ARC_NODE = "霁梦_必杀键弧"
ULT2_INNER_NODE = "霁梦_大招内圈蓝底"
WHITE_LAMP_NODES = ["霁梦_白球灯1", "霁梦_白球灯2", "霁梦_白球灯3", "霁梦_白球灯4"]
