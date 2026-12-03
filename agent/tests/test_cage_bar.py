"""囚笼次数条读数：量"蓝长 / (蓝长 + 底槽长)"。

真机形态（2026-12-03 截图实测，1280×720）：条在卡框下方 3px、左缘对齐、满格 243px、
用一次少 1/3；底槽始终画满，所以用底槽当分母，分辨率无关。

这一层是纯图像函数，测试直接用合成图，不依赖 MaaFramework。
"""

from __future__ import annotations

import numpy as np
import pytest

from action.basics.selection.cage_bar import BLUE, TRACK, UNAVAILABLE, measure_cage

BACKGROUND = (230, 230, 230)
CARD = (100, 100, 92, 91)
FULL_BAR = 243  # 满格（1280 坐标实测）
BAR_HEIGHT = 5


def _image(
    *, blue_len: int, track_len: int, color=TRACK, box=CARD, bar_height: int = BAR_HEIGHT
) -> np.ndarray:
    """画一张只有"卡 + 次数条"的合成图（BGR）：底槽铺 ``color``，左侧 ``blue_len`` 覆盖成蓝。"""
    image = np.zeros((720, 1280, 3), dtype=np.uint8)
    image[:, :] = BACKGROUND
    x, y, w, h = box
    top = y + h + 3
    left = x
    if track_len:
        image[top : top + bar_height, left : left + track_len] = color
    if blue_len:
        image[top : top + bar_height, left : left + blue_len] = BLUE
    return image


class TestMeasure:
    @pytest.mark.parametrize(
        ("blue_len", "expected"),
        [
            (FULL_BAR, 3),
            (162, 2),
            (81, 1),
            (0, 0),
        ],
    )
    def test_counts_by_blue_ratio(self, blue_len, expected):
        image = _image(blue_len=blue_len, track_len=FULL_BAR)

        reading = measure_cage(image, CARD)

        assert reading.known, "底槽在就应该读得出次数"
        assert reading.count == expected

    def test_two_thirds_is_not_read_as_three(self):
        """旧的三个探针会把 2/3 读成 3（探针骑在 2/3 边界上），这里必须读成 2。"""
        image = _image(blue_len=162, track_len=FULL_BAR)

        assert measure_cage(image, CARD).count == 2

    def test_one_third_is_not_read_as_two(self):
        image = _image(blue_len=81, track_len=FULL_BAR)

        assert measure_cage(image, CARD).count == 1

    def test_unavailable_bar(self):
        image = _image(blue_len=0, track_len=FULL_BAR, color=UNAVAILABLE)

        reading = measure_cage(image, CARD)

        assert reading.unavailable is True
        assert reading.count == 0

    def test_missing_bar_is_unknown(self):
        """连底槽都没有（界面不对/加载中）→ 未知，调用方应照旧点击。"""
        image = _image(blue_len=0, track_len=0)

        reading = measure_cage(image, CARD)

        assert reading.known is False

    def test_short_track_is_unknown(self):
        """太短的横带多半不是进度条，别拿它当 0 次。"""
        image = _image(blue_len=0, track_len=100)

        assert measure_cage(image, CARD).known is False

    def test_scales_with_card_size(self):
        """条长按卡框等比缩放时，读数不变（分母用底槽，不是硬编码 243）。"""
        big_card = (100, 100, 184, 182)  # 卡框放大一倍：条也放大一倍
        image = _image(blue_len=324, track_len=486, box=big_card, bar_height=10)

        assert measure_cage(image, big_card).count == 2

    @pytest.mark.parametrize("image", [None, b"not-an-image", np.zeros((0, 0, 3), dtype=np.uint8)])
    def test_non_image_input_is_unknown(self, image):
        assert measure_cage(image, CARD).known is False

    def test_box_outside_image_is_unknown(self):
        image = _image(blue_len=FULL_BAR, track_len=FULL_BAR)

        assert measure_cage(image, (1200, 700, 92, 91)).known is False
