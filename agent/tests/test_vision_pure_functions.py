"""resolve_ball_colors（形态球色转换）与能量视觉纯函数测试。

全角色共用：深红囚影等形态转换、energy_bar_value 的输入防御。
"""

from __future__ import annotations

import numpy as np
import pytest

from action.combat.actions.signal_ball_strategy import resolve_ball_colors
from action.combat.actions.energy_vision import energy_bar_value


class TestResolveBallColors:
    def test_transform_maps_blue_to_red(self):
        # 深红囚影大太刀形态：蓝球随机转红
        seq = ["blue", "red", "blue", None]
        out = resolve_ball_colors(seq, {"blue": "red"})
        assert out == ["red", "red", "red", None]

    def test_empty_mapping_returns_original(self):
        seq = ["blue", "red"]
        assert resolve_ball_colors(seq, {}) == seq

    def test_none_mapping_returns_original(self):
        seq = ["blue", "yellow"]
        assert resolve_ball_colors(seq, None) == seq

    def test_preserves_none_slots(self):
        assert resolve_ball_colors([None] * 8, {"blue": "red"}) == [None] * 8

    def test_does_not_mutate_input(self):
        seq = ["blue", "red"]
        resolve_ball_colors(seq, {"blue": "yellow"})
        assert seq == ["blue", "red"]

    def test_unknown_color_passthrough(self):
        out = resolve_ball_colors(["purple"], {"blue": "red"})
        assert out == ["purple"]

    def test_original_list_not_mutated_by_mapping(self):
        seq = ["blue"]
        resolve_ball_colors(seq, {"blue": "red"})
        assert seq == ["blue"]


class TestEnergyBarValue:
    def test_none_image_returns_zero(self):
        assert energy_bar_value(None) == 0

    def test_black_image_returns_zero(self):
        assert energy_bar_value(np.zeros((720, 1280, 3), dtype=np.uint8)) == 0

    def test_wrong_shape_handled(self):
        # 小图/灰图不能抛异常
        assert energy_bar_value(np.zeros((5, 5, 3), dtype=np.uint8)) == 0
