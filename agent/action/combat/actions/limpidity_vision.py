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

import numpy as np

__all__ = [
    "LIMPIDITY_KEYS",
    "LIMPIDITY_FORM_MAP",
    "FORM_P1",
    "FORM_P2",
    "detect_form",
    "white_ball_count",
    "flow_shadow_ratio",
    "ult_key_ready",
    "ult2_energy_ready",
]

FORM_P1 = "P1"
FORM_P2 = "P2"

# 形态判定映射（角色知识）：通用框架按此表判定
LIMPIDITY_FORM_MAP: dict[str, str] = {
    "all_blue": FORM_P2,        # 全蓝 = 潜梦形态（官方：一段大后红黄一比一转蓝）
    "any_red_yellow": FORM_P1,  # 含红/黄 = 常态形态
}

# 形态专属键位（管线坐标 1280×720）
LIMPIDITY_KEYS: dict[str, tuple[int, int]] = {
    # 白色羽刃键：P1 普攻 / 长按；P2 键位中心偏左约 50px，用 P1 坐标会落在键外
    "attack_p1": (1200, 620),
    "attack_p2": (1150, 618),
    # 奔跑人形键：闪避（P1 天闪霆光 / P2 叠光）
    "dodge": (1048, 620),
    # 必杀键：P1 潜梦 / P2 镜映新生，同一位置（已实测）
    "ult": (915, 690),
    # 镜刃球：球栏右缘圆盘（标定命中：白球 3→2）/ 白双飞刃键（标定命中：2→1）
    "mirror": (1203, 449),
    "mirror_alt": (1170, 511),
}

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


def white_ball_count(image) -> int:
    """白球指示灯计数（0~4）。

    镜刃球上方一排白色圆图标，每颗白球点亮一个；
    实测最多显示 3 颗（实际 4 颗时第 4 颗可能不亮），故判定要配合
    「点镜刃球后是否清零」双重确认。
    """
    if image is None:
        return 0
    import cv2

    hsv = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2HSV)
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


# P2 必杀键（双人剪影大圆键）中心与环带半径
_ULT_KEY_CENTER = (902, 610)
_ULT_KEY_R_IN = 38
_ULT_KEY_R_OUT = 62
# 键显示 = 能量够（用户规则：能量不足时大招图标不显示）；
# 青蓝装饰弧的像素占比低于阈值视为「键未显示 / 暗态」
_ULT_KEY_MIN_ARC_RATIO = 0.010


def ult_key_ready(image) -> bool:
    """霁梦 P2 必杀键是否处于「可放」状态（键显示且高亮）。

    官方/实战规则：**能量不足时大招图标不显示**——因此「键在不在、亮不亮」
    就是霁梦必杀能量的可靠判据（左上那条是**大招伤害加成**，不是必杀能量）。
    """
    if image is None or not hasattr(image, "shape"):
        return False
    import cv2

    hsv = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2HSV)
    height, width = hsv.shape[:2]
    cx, cy = _ULT_KEY_CENTER
    x0, x1 = max(0, cx - _ULT_KEY_R_OUT), min(width, cx + _ULT_KEY_R_OUT)
    y0, y1 = max(0, cy - _ULT_KEY_R_OUT), min(height, cy + _ULT_KEY_R_OUT)
    if x1 <= x0 or y1 <= y0:
        return False
    roi = hsv[y0:y1, x0:x1]
    ys, xs = np.mgrid[y0:y1, x0:x1]
    rr = np.sqrt((xs - cx) ** 2.0 + (ys - cy) ** 2.0)
    ring = (rr >= _ULT_KEY_R_IN) & (rr <= _ULT_KEY_R_OUT)
    if not ring.any():
        return False
    h_, s_, v_ = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    arc = ring & (h_ >= 85) & (h_ <= 135) & (s_ >= 110) & (v_ >= 175)
    ratio = float(arc.sum()) / float(ring.sum())
    return ratio >= _ULT_KEY_MIN_ARC_RATIO


# P2 必杀键中心（放大图标定：裁剪区 x840-960/y555-675 的中心）
_ULT2_CENTER = (900, 615)
# 二段大能量判据（2026-12-05 标定）：
# 能量满时长按普攻后，大圆键**内圈变蓝色亮底**（蓝像素 48%、V均值156），
# 外圈青蓝弧整圈亮起（37%）；能量不足时内圈暗（4%、V86）、外圈只亮 1/4（9%）。
_ULT2_FILL_MIN = 0.25  # 内圈蓝像素占比阈值（满 48% / 不足 4%）


def ult2_energy_ready(image) -> bool:
    """二段大「镜映新生」所需的必杀能量是否满（霁梦专属判据）。

    左上能量条读数在 P2 下会**卡住不刷新**（实测二段大后仍显示 57），
    因此改用大招键的视觉状态：能量满时键**内圈亮蓝底 + 外圈青蓝弧整圈亮**。
    """
    if image is None or not hasattr(image, "shape"):
        return False
    import cv2

    hsv = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2HSV)
    cx, cy = _ULT2_CENTER
    x0, x1 = max(0, cx - 40), min(hsv.shape[1], cx + 40)
    y0, y1 = max(0, cy - 40), min(hsv.shape[0], cy + 40)
    if x1 - x0 < 80 or y1 - y0 < 80:
        return False
    patch = hsv[y0:y1, x0:x1]
    yy, xx = np.mgrid[0:patch.shape[0], 0:patch.shape[1]]
    dx = xx - (cx - x0)
    dy = yy - (cy - y0)
    rr = np.sqrt(dx ** 2 + dy ** 2)
    inner = (rr >= 15) & (rr <= 30)
    if not inner.any():
        return False
    h_, s_, v_ = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
    blue_fill = (
        inner
        & (h_ >= 90) & (h_ <= 130)
        & (s_ >= 50) & (v_ >= 80)
    )
    ratio = float(blue_fill.sum()) / float(inner.sum())
    return ratio >= _ULT2_FILL_MIN


def flow_shadow_ratio(image) -> float:
    """流影值条填充比例（0~1，仅作相对参考；底噪约 0.52）。

    优先用「(4 − 白球剩余) × 25%」推导，本函数仅用于验证耗尽。
    """
    if image is None:
        return 0.0
    import cv2

    hsv = cv2.cvtColor(np.asarray(image), cv2.COLOR_BGR2HSV)
    roi = hsv[_FLOW_ROI_Y0:_FLOW_ROI_Y1, _FLOW_ROI_X0:_FLOW_ROI_X1]
    if roi.size == 0:
        return 0.0
    mask = (
        (roi[:, :, 0] >= 85)
        & (roi[:, :, 0] <= 110)
        & (roi[:, :, 1] >= 100)
        & (roi[:, :, 2] >= 150)
    )
    cols = np.nonzero(mask.sum(axis=0))[0]
    if not len(cols):
        return 0.0
    span = int(cols.max()) + 1
    return min(1.0, span / 170.0)
