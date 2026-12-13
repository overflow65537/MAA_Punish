"""通用形态判定纯函数测试（全角色共用，零真机依赖）。

覆盖 issue #197 评审 B3/B4：
- all_<color> 规则的最少有效槽数门槛（单槽噪声不得触发形态切换）
- has_ / any_ 规则匹配
"""

from __future__ import annotations


from action.combat.actions.form_vision import detect_form

MAP = {
    "all_blue": "P2",
    "has_red": "P1",
    "any_red_yellow": "WARM",
}


class TestAllRuleMinSlots:
    """B3：单槽误判不能切换形态。"""

    def test_single_blue_slot_returns_none(self):
        assert detect_form(["blue"] + [None] * 7, MAP) is None

    def test_three_blue_slots_returns_none(self):
        assert detect_form(["blue"] * 3 + [None] * 5, MAP) is None

    def test_four_blue_slots_switch(self):
        assert detect_form(["blue"] * 4 + [None] * 4, MAP) == "P2"

    def test_all_eight_blue_switch(self):
        assert detect_form(["blue"] * 8, MAP) == "P2"

    def test_all_blue_with_red_noise_falls_back_to_has_red(self):
        # 7 蓝 + 1 红：不满足 all_blue（all 要求全部一致），落到 has_red
        assert detect_form(["blue"] * 7 + ["red"], MAP) == "P1"


class TestHasAndAnyRules:
    def test_has_red_single_slot(self):
        # has_ 规则不受最少槽数门槛限制（P1 是安全回退态）
        assert detect_form(["red"] + [None] * 7, MAP) == "P1"

    def test_any_red_yellow(self):
        assert detect_form(["yellow"] * 2 + [None] * 6, MAP) == "WARM"


class TestEdgeCases:
    def test_none_sequence(self):
        assert detect_form(None, MAP) is None

    def test_all_none_slots(self):
        assert detect_form([None] * 8, MAP) is None

    def test_unknown_rule_ignored(self):
        assert detect_form(["blue"] * 4, {"no_such_prefix_x": "X"}) is None
