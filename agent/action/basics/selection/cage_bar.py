"""囚笼「剩余次数」的读数：量角色卡下方那条蓝色进度条的长度。

真机形态（2026-12-03 截图实测，1280×720 坐标）：

- 条在**角色卡模板框正下方 3px**，左端与卡框左缘对齐，满格 **243px**、高 **4~5px**；
- 用一次少 1/3：满 243 / 剩 2 次 162 / 剩 1 次 81 / 0 次只剩深灰底槽；
- 颜色：蓝 ``(53,175,248)`` RGB、底槽深灰 ``~(77,79,81)``、不可用态灰蓝 ``~(120,131,148)``。

所以判读方式不是"三个探针在不在"，而是 **蓝长 ÷ (蓝长 + 底槽长)** ——底槽给分母，
天然跟着分辨率缩放。旧的 ``识别囚笼次数1/2/3`` 三个探针正好骑在 1/3、2/3 边界上，
会把"剩 1 次"读成 2、"剩 2 次"读成 3。

约定：图像是 **BGR**（MaaFramework / OpenCV 的顺序），下面的常量也按 BGR 写。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

# BGR
BLUE = (248, 175, 53)
TRACK = (81, 79, 77)
UNAVAILABLE = (148, 131, 120)

BLUE_TOL = 45
TRACK_TOL = 22
UNAVAILABLE_TOL = 35

# 条相对角色卡框的几何（按 1280×720 的 92×91 卡框校准，其余按卡框尺寸等比缩放）
GAP_BELOW_CARD = 3  # 条顶 = 卡框底边再往下 3px
BAND_HEIGHT_RATIO = 15  # 条高 ≈ 卡框高 / 15（91 → 6）
MAX_BAR_RATIO = 3.2  # 条最长 ≈ 卡框宽 × 3.2（92 → 294，满格 243）
MIN_TRACK_RATIO = 0.55  # 底槽至少占满格的这个比例，否则认为没找到条

MAX_COUNT = 3


@dataclass(frozen=True)
class CageReading:
    """一次读数的结果。

    ``count`` 为 ``None`` 表示"没读到条"（界面不对/加载中/被遮挡），调用方应按
    **未知**处理（宁可照常点一次，也不要因为读不到就把人跳过）。
    """

    count: int | None
    unavailable: bool = False
    blue: int = 0
    track: int = 0

    @property
    def known(self) -> bool:
        return self.count is not None


def _classify(column: np.ndarray) -> str:
    """按一条竖列的多数像素归类：blue / track / unavailable / other。"""
    values = column.reshape(-1, 3).astype(np.int16)
    total = len(values)
    if total == 0:
        return "other"

    def _count(target: tuple[int, int, int], tol: int) -> int:
        diff = np.abs(values - np.array(target, dtype=np.int16)).max(axis=1)
        return int((diff <= tol).sum())

    grayish = (values.min(axis=1) >= 55) & (values.max(axis=1) <= 110)
    grayish &= (values.max(axis=1) - values.min(axis=1)) <= 22

    blue = _count(BLUE, BLUE_TOL)
    track = _count(TRACK, TRACK_TOL) + int(grayish.sum())
    unavailable = _count(UNAVAILABLE, UNAVAILABLE_TOL)

    need = max(1, total // 2)  # 过半数即可，容忍 1~2 行抗锯齿/背景
    if blue >= need:
        return "blue"
    if track >= need:
        return "track"
    if unavailable >= need:
        return "unavailable"
    return "other"


def _band(box: tuple[int, int, int, int], image_shape: tuple[int, ...]):
    """卡框 → 进度条横带 (y0, y1, x0, x1)，越界部分裁掉。"""
    x, y, w, h = box
    max_len = max(1, int(round(w * MAX_BAR_RATIO)))
    band_h = max(3, int(round(h / BAND_HEIGHT_RATIO)))
    y0 = y + h + GAP_BELOW_CARD
    y1 = y0 + band_h
    x0 = max(0, x)
    x1 = min(image_shape[1], x0 + max_len)
    y0 = max(0, min(image_shape[0], y0))
    y1 = max(y0, min(image_shape[0], y1))
    return y0, y1, x0, x1


def measure_cage(image: Any, box: tuple[int, int, int, int]) -> CageReading:
    """量一张卡下方的次数条。

    ``image``：BGR 截图（``numpy.ndarray``，允许 ``None`` → 返回未知）。
    ``box``：角色卡模板命中的框 ``(x, y, w, h)``。
    """
    if image is None:
        return CageReading(count=None)
    try:
        array = np.asarray(image)
    except Exception:  # noqa: BLE001 - 非图像输入按未知处理
        return CageReading(count=None)
    if array.ndim != 3 or array.shape[2] < 3 or array.size == 0:
        return CageReading(count=None)

    y0, y1, x0, x1 = _band(tuple(int(v) for v in box), array.shape)
    if y1 <= y0 or x1 <= x0:
        return CageReading(count=None)
    band = array[y0:y1, x0:x1, :3]

    max_len = x1 - x0
    states = [_classify(band[:, index, :]) for index in range(max_len)]

    # 条从卡框左缘开始；允许最前面 2 列是抗锯齿的过渡色
    start = 0
    while start < min(4, len(states)) and states[start] not in ("blue", "track", "unavailable"):
        start += 1
    if start >= len(states) or states[start] not in ("blue", "track", "unavailable"):
        return CageReading(count=None)

    blue = 0
    track = 0
    unavailable = 0
    index = start
    while index < len(states) and states[index] == "blue":
        blue += 1
        index += 1
    while index < len(states) and states[index] == "track":
        track += 1
        index += 1
    if blue == 0 and track == 0:
        while index < len(states) and states[index] == "unavailable":
            unavailable += 1
            index += 1
        if unavailable:
            return CageReading(count=0, unavailable=True, blue=0, track=unavailable)
        return CageReading(count=None)

    total = blue + track
    if total < max_len * MIN_TRACK_RATIO:
        # 底槽太短：可能不是进度条（卡面被挡/别的蓝色元素），按未知处理
        return CageReading(count=None, blue=blue, track=track)

    count = int(round(MAX_COUNT * blue / total))
    return CageReading(count=max(0, min(MAX_COUNT, count)), blue=blue, track=total)
