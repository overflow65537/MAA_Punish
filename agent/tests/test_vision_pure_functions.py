"""resolve_ball_colors（形态球色转换）与能量视觉纯函数测试。

全角色共用：深红囚影等形态转换、energy_bar_value 的输入防御。
"""

from __future__ import annotations

from types import SimpleNamespace

from action.combat.actions.energy_vision import energy_bar_value
from action.combat.actions.signal_ball_strategy import resolve_ball_colors


class TestResolveBallColors:
    def test_transform_maps_blue_to_red(self):
        # 深红囚影大太刀形态：蓝球随机转红
        seq = ["blue", "red", "blue", None]
        out = resolve_ball_colors(seq, {"blue": "red"})
        assert out == ["red", "red", "red", None]

    def test_none_mapping_returns_original(self):
        """没有形态转换的角色传 None：原样返回，不做任何 remap。"""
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


class TestEnergyBarValue:
    def test_none_result_returns_zero(self):
        assert energy_bar_value(None) == 0

    def test_miss_returns_zero(self):
        assert energy_bar_value(SimpleNamespace(hit=False)) == 0
        assert energy_bar_value(SimpleNamespace(hit=True, best_result=None)) == 0

    def test_maps_color_match_box_to_energy(self):
        full = SimpleNamespace(
            hit=True, best_result=SimpleNamespace(box=(15, 52, 243, 20))
        )
        half = SimpleNamespace(
            hit=True, best_result=SimpleNamespace(box=(15, 52, 122, 20))
        )
        assert energy_bar_value(full) == 120
        assert energy_bar_value(half) == 60

    def test_shifted_hud_box_uses_same_scale(self):
        standard = SimpleNamespace(
            hit=True,
            best_result=SimpleNamespace(box=(15, 52, 122, 20)),
        )
        shifted = SimpleNamespace(
            hit=True,
            best_result=SimpleNamespace(box=(60, 52, 122, 20)),
        )
        assert energy_bar_value(standard) == energy_bar_value(shifted) == 60

    def test_malformed_box_returns_zero(self):
        bad = SimpleNamespace(hit=True, best_result=SimpleNamespace(box=(1, 2)))
        assert energy_bar_value(bad) == 0
