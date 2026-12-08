"""战斗中「按键提示」图标检测（通用感知层，numpy 版，零 opencv 依赖）。

2026-12-08 用 PC 端截图标定：部分 Boss 机制（如肉鸽「陆3-长耳兔」）会在场景里
弹出一个天蓝色圆形图标（白色人形图案 + 白色外圈），下方标注要按的键，
例如「LeftCtrl+Q」。不按对应按键战斗不会继续。

本模块只负责找图标位置（天蓝色圆盘，1280×720 下半径约 20 px），
按键文字由调用方对图标下方做 OCR 读取。

坐标基于 1280×720 管线画面；输入为 BGR（MaaFramework 截图格式）。
"""

from __future__ import annotations

from typing import Any, NamedTuple

import numpy as np

__all__ = ["KeyPrompt", "find_key_prompt"]

# 检测窗口：圆盘（实测半径约 20 px）内接正方形约 28 px，取 22 px 留余量
_WIN = 22
# 窗口内「天蓝 + 白」至少占这么多，天蓝至少占这么多
_MIN_FILL = 0.80
_MIN_BLUE = 0.40
_MIN_WHITE = 0.04
# 全屏搜（门在画面下方时提示也在下方），只排除固定 HUD 区：信号球行、右下按键、左上血条
_EXCLUDE_RECTS: tuple[tuple[int, int, int, int], ...] = (
    (540, 430, 1280, 560),
    (820, 560, 1280, 720),
    (0, 0, 260, 90),
)


class KeyPrompt(NamedTuple):
    cx: int
    cy: int
    radius: int  # 圆盘半径（管线坐标）


def _box_sum(ii: np.ndarray, size: int) -> np.ndarray:
    """积分图求所有 size×size 窗口的和，返回 (H-size+1, W-size+1)。"""
    return ii[size:, size:] - ii[:-size, size:] - ii[size:, :-size] + ii[:-size, :-size]


def _integral(mask: np.ndarray) -> np.ndarray:
    ii = np.zeros((mask.shape[0] + 1, mask.shape[1] + 1), dtype=np.int32)
    ii[1:, 1:] = mask.astype(np.int32).cumsum(0).cumsum(1)
    return ii


def find_key_prompt(image: Any) -> KeyPrompt | None:
    """找按键提示图标，返回中心（管线坐标）；没有返回 None。"""
    if image is None:
        return None
    arr = np.asarray(image)
    if arr.ndim != 3 or arr.shape[2] < 3:
        return None
    h, w = arr.shape[:2]
    sx, sy = w / 1280.0, h / 720.0
    # 缩到 1280×720 网格再算（隔行采样，够用且快）
    if (w, h) != (1280, 720):
        ys = (np.arange(720) * sy).astype(int).clip(0, h - 1)
        xs = (np.arange(1280) * sx).astype(int).clip(0, w - 1)
        arr = arr[ys][:, xs]
    region = arr[:, :, :3].astype(np.int16)  # 拷贝，下面就地抹掉 HUD 区
    for x0, y0, x1, y1 in _EXCLUDE_RECTS:
        region[y0:y1, x0:x1] = 0
    b, g, r = region[:, :, 0], region[:, :, 1], region[:, :, 2]
    blue = (r < 140) & (g > 110) & (g < 205) & (b > 195) & ((b - r) > 75) & ((b - g) > 20)
    mn = region.min(axis=2)
    white = mn > 195
    n = _WIN * _WIN
    blue_sum = _box_sum(_integral(blue), _WIN)
    white_sum = _box_sum(_integral(white), _WIN)
    ok = (
        (blue_sum >= _MIN_BLUE * n)
        & ((blue_sum + white_sum) >= _MIN_FILL * n)
        & (white_sum >= _MIN_WHITE * n)
    )
    if not ok.any():
        return None
    # 取天蓝最多的窗口
    score = np.where(ok, blue_sum, -1)
    y, x = np.unravel_index(int(score.argmax()), score.shape)
    cx = int(x + _WIN // 2)
    cy = int(y + _WIN // 2)
    return _verify_disc(blue, cx, cy)


# 圆盘校验：某个半径上一圈 ≥ 该比例是天蓝，往外 _EDGE_GAP px 就降到 ≤ _MAX_OUTSIDE
_MIN_RING = 0.75
_MAX_OUTSIDE = 0.15
_EDGE_GAP = 6
_ANGLES = np.linspace(0, 2 * np.pi, 72, endpoint=False)


def _ring_blue(blue: np.ndarray, cx: float, cy: float, radius: int) -> float:
    h, w = blue.shape
    py = (cy + radius * np.sin(_ANGLES)).astype(int)
    px = (cx + radius * np.cos(_ANGLES)).astype(int)
    inside = (py >= 0) & (py < h) & (px >= 0) & (px < w)
    if inside.sum() < len(_ANGLES) * 0.8:
        return 0.0
    return float(blue[py[inside], px[inside]].mean())


def _verify_disc(blue: np.ndarray, cx: int, cy: int) -> KeyPrompt | None:
    """
    确认是「边缘清晰的实心天蓝圆」：实测提示图标在半径 18~22 处一圈约 85% 为天蓝，
    外推 6 px 降到 ~0；技能特效、闪电等蓝色是散开的一片，没有清晰圆边。
    """
    y0, x0 = max(cy - 35, 0), max(cx - 35, 0)
    sub = blue[y0 : cy + 35, x0 : cx + 35]
    ys, xs = np.nonzero(sub)
    if len(ys) == 0:
        return None
    ccy, ccx = float(ys.mean() + y0), float(xs.mean() + x0)
    for radius in range(12, 30, 2):
        if _ring_blue(blue, ccx, ccy, radius) < _MIN_RING:
            continue
        if _ring_blue(blue, ccx, ccy, radius + _EDGE_GAP) <= _MAX_OUTSIDE:
            return KeyPrompt(int(round(ccx)), int(round(ccy)), radius + 2)
    return None
