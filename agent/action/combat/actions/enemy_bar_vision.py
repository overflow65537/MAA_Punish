"""顶部敌人血条检测（通用感知层，numpy 版，零 opencv 依赖）。

2026-12-08 用 PC 端截图标定：锁定 / 存在敌人时，画面顶部中间会出现
「敌人名字 + 横向血条」（白色血量段，精英 / Boss 下方再加一条黄色护盾段，
部分敌人有红色段）；清完一波、下一波要走到场地中间才会刷出时，顶部是空的。

用途：战斗中顶部血条连续消失若干秒 → 判定「附近没有敌人」，
由 CombatTask 触发探索走位，避免角色在场地边缘一直打空气。

坐标基于 1280×720 管线画面；输入为 BGR（MaaFramework 截图格式）。
"""

from __future__ import annotations

from typing import Any

import numpy as np

__all__ = ["enemy_bar_visible", "enemy_bar_score"]

# 血条 ROI（管线坐标）：x 395~890、y 42~70，覆盖白色血量段（y≈48~51）与黄色段（y≈62~64）
_ROI_X0, _ROI_X1 = 395, 890
_ROI_Y0, _ROI_Y1 = 42, 70
# 单行「血条色」像素数达到该值即认为有血条（满条约 475 px；残血时更短）
_MIN_ROW_PIXELS = 40
# 同时要求是连续的横线：至少这么多行达到半数阈值，避免零散亮点（天空、特效）误判
_MIN_BAR_ROWS = 2


def enemy_bar_score(image: Any) -> int:
    """返回 ROI 内「血条色」像素最多的一行的像素数（0 表示完全没有）。

    血条色：白（三通道都 >200 且接近灰）、黄（R、G 高 B 低）、红（R 高 G、B 低）。
    """
    if image is None:
        return 0
    arr = np.asarray(image)
    if arr.ndim != 3 or arr.shape[2] < 3:
        return 0
    h, w = arr.shape[:2]
    if (w, h) != (1280, 720):
        # 非管线分辨率：按比例换算 ROI
        sx, sy = w / 1280.0, h / 720.0
        x0, x1 = int(_ROI_X0 * sx), int(_ROI_X1 * sx)
        y0, y1 = int(_ROI_Y0 * sy), int(_ROI_Y1 * sy)
    else:
        x0, x1, y0, y1 = _ROI_X0, _ROI_X1, _ROI_Y0, _ROI_Y1
    roi = arr[y0:y1, x0:x1, :3].astype(np.int16)
    if roi.size == 0:
        return 0
    b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    mx = roi.max(axis=2)
    mn = roi.min(axis=2)
    white = (mn > 200) & ((mx - mn) < 40)
    yellow = (r > 180) & (g > 160) & (b < 110)
    red = (r > 180) & (g < 90) & (b < 90)
    mask = white | yellow | red
    rows = mask.sum(axis=1)
    if rows.size == 0:
        return 0
    strong = int((rows >= _MIN_ROW_PIXELS // 2).sum())
    if strong < _MIN_BAR_ROWS:
        return 0
    return int(rows.max())


def enemy_bar_visible(image: Any) -> bool:
    """画面顶部是否有敌人血条。"""
    return enemy_bar_score(image) >= _MIN_ROW_PIXELS


# 血条结构（2026-12-08 放大实测）：白色血量段 y≈50~58，从 x≈403 向右填充，
# 其后是淡红「刚损失」段和半透明灰底槽（到 x≈877）；黄色护盾线 y≈62~65。
_BAR_LEFT = 400
_BAR_RIGHT = 885
_HP_ROWS = (46, 61)
_SHIELD_ROWS = (60, 69)
_RUN_GAP = 3  # 允许连续段中间断开的像素数（抗压缩噪点）


def _left_run(mask_rows: np.ndarray) -> int:
    """每行从左端开始的连续 True 长度（允许小断口），取各行最大值。"""
    best = 0
    for row in mask_rows:
        xs = np.flatnonzero(row)
        if xs.size == 0 or xs[0] > 12:
            continue
        gaps = np.flatnonzero(np.diff(xs) > _RUN_GAP + 1)
        end = xs[gaps[0]] if gaps.size else xs[-1]
        best = max(best, int(end - xs[0] + 1))
    return best


def enemy_bar_levels(image: Any) -> tuple[int, int] | None:
    """
    读顶部敌人血条的 (白色血量长度, 黄色护盾长度)，单位 px（满条约 475）。
    没有血条返回 None。用于判断「攻击有没有打到人」：打得到时几秒内一定会变。
    """
    if not enemy_bar_visible(image):
        return None
    arr = np.asarray(image)
    h, w = arr.shape[:2]
    if (w, h) != (1280, 720):
        ys = (np.arange(720) * (h / 720.0)).astype(int).clip(0, h - 1)
        xs = (np.arange(1280) * (w / 1280.0)).astype(int).clip(0, w - 1)
        arr = arr[ys][:, xs]
    roi = arr[_HP_ROWS[0] : _SHIELD_ROWS[1], _BAR_LEFT:_BAR_RIGHT, :3].astype(np.int16)
    b, g, r = roi[:, :, 0], roi[:, :, 1], roi[:, :, 2]
    mn = roi.min(axis=2)
    mx = roi.max(axis=2)
    white = (mn > 200) & ((mx - mn) < 40)
    yellow = (r > 180) & (g > 160) & (b < 110)
    hp_end = _HP_ROWS[1] - _HP_ROWS[0]
    sh_start = _SHIELD_ROWS[0] - _HP_ROWS[0]
    return _left_run(white[:hp_end]), _left_run(yellow[sh_start:])
