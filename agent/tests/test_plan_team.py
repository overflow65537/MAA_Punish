"""P2 决策层：``plan_team`` 的规则单测。

覆盖需求 §6 / R16 的每条硬规则：元素优先于代数、同元素按代数、R 万能位、
Y/B 缺类型留空不跨类型补位、本体/试用去重、cage 过滤、size 截断、
空池无效计划、角色不在表里被跳过。
"""

from __future__ import annotations

import logging

from action.basics.selection import plan_team as plan_team_module
from action.basics.selection.cache import BoxCache
from action.basics.selection.plan_team import plan_team
from action.basics.selection.types import Card, LevelCondition, TeamPlan


def role(role_type: str, **metadata: int) -> dict:
    """角色表条目：类型 + metadata（元素分 / generation）。"""
    return {"type": role_type, "name": role_type[:2], "metadata": dict(metadata)}


def make_cache(*rows: tuple[str, str, int, int]) -> BoxCache:
    """``(元素, 名字, 战力, cage)`` 行 → BoxCache。战力是同分时的 tie-break。"""
    elements: dict[str, list[Card]] = {}
    for element, name, power, cage in rows:
        elements.setdefault(element, []).append(
            Card(name=name, power=power, cage=cage)
        )
    return BoxCache(elements=elements)


class TestElementScore:
    def test_element_score_beats_generation(self):
        """冰属性关卡里，冰系 2 代压过火系 3 代。"""
        roles = {
            "冰攻": role("Attacker", ice=100, generation=2),
            "火攻": role("Attacker", fire=100, generation=3),
        }
        cache = make_cache(("ice", "冰攻", 1, 3), ("fire", "火攻", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "冰攻"

    def test_higher_element_score_wins(self):
        """同元素内元素分高者优先。"""
        roles = {
            "主冰": role("Attacker", ice=100, generation=2),
            "副冰": role("Attacker", ice=60, generation=3),
        }
        cache = make_cache(("ice", "主冰", 1, 3), ("ice", "副冰", 2, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "主冰"

    def test_same_element_uses_generation(self):
        """元素分相同时比代数；代数优先于战力。"""
        roles = {
            "新": role("Attacker", ice=100, generation=3),
            "旧": role("Attacker", ice=100, generation=2),
        }
        # 「旧」的战力更高，但代数低，仍应排在后面
        cache = make_cache(("ice", "新", 6000, 3), ("ice", "旧", 8000, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "新"

    def test_missing_generation_counts_as_zero(self):
        roles = {
            "无代": role("Attacker", ice=100),
            "二代": role("Attacker", ice=100, generation=2),
        }
        cache = make_cache(("ice", "无代", 2, 3), ("ice", "二代", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "二代"

    def test_without_element_everyone_scores_full(self):
        """关卡没指定元素时元素分一律 100，由代数 / 战力决定。"""
        roles = {
            "火攻": role("Attacker", fire=100, generation=3),
            "冰攻": role("Attacker", ice=100, generation=2),
        }
        cache = make_cache(("ice", "冰攻", 1, 3), ("fire", "火攻", 1, 3))

        plan = plan_team(cache, LevelCondition(element=""), roles)

        assert plan.R == "火攻"

    def test_role_without_requested_element_scores_zero(self):
        roles = {
            "冰攻": role("Attacker", ice=100, generation=1),
            "杂色": role("Attacker", fire=100, generation=3),
        }
        cache = make_cache(("ice", "冰攻", 1, 3), ("fire", "杂色", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "冰攻"


class TestSlotAssignment:
    def test_fills_r_y_b_by_type(self):
        roles = {
            "进攻": role("Attacker", ice=100, generation=3),
            "装甲": role("Tank", ice=100, generation=3),
            "辅助": role("Support", ice=100, generation=3),
        }
        cache = make_cache(
            ("ice", "进攻", 1, 3), ("ice", "装甲", 2, 3), ("ice", "辅助", 3, 3)
        )

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert (plan.R, plan.Y, plan.B) == ("进攻", "装甲", "辅助")
        assert plan.count == 3

    def test_r_is_wildcard_when_no_attacker(self):
        """没有进攻型时 R 取装甲/辅助里最好的，Y 留空不跨类型补位。"""
        roles = {
            "装甲": role("Tank", ice=100, generation=3),
            "辅助": role("Support", ice=100, generation=3),
        }
        # 同分时看战力：装甲更高，优先它
        cache = make_cache(("ice", "装甲", 7000, 3), ("ice", "辅助", 6000, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "装甲"
        assert plan.Y == ""
        assert plan.B == "辅助"
        assert plan.count == 2

    def test_r_wildcard_can_be_support(self):
        roles = {"辅助": role("Support", ice=100, generation=3)}
        cache = make_cache(("ice", "辅助", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "辅助"
        assert plan.Y == ""
        assert plan.B == ""

    def test_r_wildcard_keeps_second_tank(self):
        """R 万能位拿走最好的装甲后，Y 仍从剩下的装甲里取。"""
        roles = {
            "装甲一": role("Tank", ice=100, generation=3),
            "装甲二": role("Tank", ice=100, generation=2),
        }
        cache = make_cache(("ice", "装甲一", 2, 3), ("ice", "装甲二", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert (plan.R, plan.Y, plan.B) == ("装甲一", "装甲二", "")
        assert plan.count == 2

    def test_missing_tank_leaves_y_empty(self):
        roles = {
            "进攻": role("Attacker", ice=100, generation=3),
            "辅助": role("Support", ice=100, generation=3),
        }
        cache = make_cache(("ice", "进攻", 1, 3), ("ice", "辅助", 2, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "进攻"
        assert plan.Y == ""
        assert plan.B == "辅助"

    def test_missing_support_leaves_b_empty(self):
        roles = {
            "进攻": role("Attacker", ice=100, generation=3),
            "装甲": role("Tank", ice=100, generation=3),
        }
        cache = make_cache(("ice", "进攻", 1, 3), ("ice", "装甲", 2, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "进攻"
        assert plan.Y == "装甲"
        assert plan.B == ""

    def test_no_cross_type_fill(self):
        """多出来的进攻型不会塞进 Y/B；缺类型就留空。"""
        roles = {
            "进攻一": role("Attacker", ice=100, generation=3),
            "进攻二": role("Attacker", ice=100, generation=2),
            "装甲": role("Tank", ice=100, generation=3),
        }
        cache = make_cache(
            ("ice", "进攻一", 1, 3), ("ice", "进攻二", 2, 3), ("ice", "装甲", 3, 3)
        )

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert (plan.R, plan.Y, plan.B) == ("进攻一", "装甲", "")
        assert plan.count == 2

    def test_only_attackers_fills_r_only(self):
        roles = {
            "进攻一": role("Attacker", ice=100, generation=3),
            "进攻二": role("Attacker", ice=100, generation=2),
        }
        cache = make_cache(("ice", "进攻一", 1, 3), ("ice", "进攻二", 2, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "进攻一"
        assert plan.count == 1


class TestDedupe:
    def test_owned_and_trial_count_as_one_role(self):
        """本体 + 试用只留一条：试用排在前面时也派本体上场。"""
        roles = {"布偶熊·骇影": role("Attacker", ice=100, generation=2)}
        cache = make_cache(
            ("ice", "布偶熊·骇影[试用]", 1, 3), ("ice", "布偶熊·骇影", 2, 3)
        )

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "布偶熊·骇影"
        assert plan.count == 1
        assert plan.is_valid() is True

    def test_owned_wins_even_when_trial_sorts_first(self):
        """本体/试用位置互换后，仍派本体上场。"""
        roles = {"布偶熊·骇影": role("Attacker", ice=100, generation=2)}
        cache = make_cache(
            ("ice", "布偶熊·骇影", 1, 3), ("ice", "布偶熊·骇影[试用]", 2, 3)
        )

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "布偶熊·骇影"

    def test_trial_used_when_owned_missing(self):
        """本体不在缓存里时，试用才轮得到，且名字保留 [试用] 后缀。"""
        roles = {"布偶熊·骇影": role("Attacker", ice=100, generation=2)}
        cache = make_cache(("ice", "布偶熊·骇影[试用]", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "布偶熊·骇影[试用]"

    def test_deduped_role_still_leaves_other_slots(self):
        roles = {
            "布偶熊·骇影": role("Attacker", ice=100, generation=2),
            "装甲": role("Tank", ice=100, generation=3),
        }
        cache = make_cache(
            ("ice", "布偶熊·骇影", 1, 3),
            ("ice", "布偶熊·骇影[试用]", 2, 3),
            ("ice", "装甲", 3, 3),
        )

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "布偶熊·骇影"
        assert plan.Y == "装甲"
        assert plan.B == ""
        assert plan.count == 2

    def test_same_role_across_elements_kept_once(self):
        roles = {"双属性": role("Attacker", ice=100, fire=100, generation=2)}
        cache = make_cache(("ice", "双属性", 1, 3), ("fire", "双属性", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "双属性"
        assert plan.count == 1


class TestCageFilter:
    def test_need_cage_skips_used_up_roles(self):
        roles = {
            "满代": role("Attacker", ice=100, generation=3),
            "余次": role("Attacker", ice=100, generation=2),
        }
        cache = make_cache(("ice", "满代", 2, 0), ("ice", "余次", 1, 2))

        plan = plan_team(cache, LevelCondition(element="ice", need_cage=True), roles)

        assert plan.R == "余次"

    def test_without_need_cage_used_up_roles_still_eligible(self):
        roles = {
            "满代": role("Attacker", ice=100, generation=3),
            "余次": role("Attacker", ice=100, generation=2),
        }
        cache = make_cache(("ice", "满代", 2, 0), ("ice", "余次", 1, 2))

        plan = plan_team(cache, LevelCondition(element="ice", need_cage=False), roles)

        assert plan.R == "满代"

    def test_all_used_up_gives_invalid_plan(self):
        roles = {"满代": role("Attacker", ice=100, generation=3)}
        cache = make_cache(("ice", "满代", 1, 0))

        plan = plan_team(cache, LevelCondition(element="ice", need_cage=True), roles)

        assert plan == TeamPlan()
        assert plan.is_valid() is False


def _full_team() -> tuple[BoxCache, dict]:
    roles = {
        "进攻": role("Attacker", ice=100, generation=3),
        "装甲": role("Tank", ice=100, generation=3),
        "辅助": role("Support", ice=100, generation=3),
    }
    cache = make_cache(
        ("ice", "进攻", 1, 3), ("ice", "装甲", 2, 3), ("ice", "辅助", 3, 3)
    )
    return cache, roles


class TestSize:
    def test_size_three_keeps_everyone(self):
        cache, roles = _full_team()

        plan = plan_team(cache, LevelCondition(element="ice", size=3), roles)

        assert (plan.R, plan.Y, plan.B) == ("进攻", "装甲", "辅助")

    def test_size_two_drops_b_first(self):
        cache, roles = _full_team()

        plan = plan_team(cache, LevelCondition(element="ice", size=2), roles)

        assert (plan.R, plan.Y, plan.B) == ("进攻", "装甲", "")
        assert plan.count == 2

    def test_size_one_drops_b_then_y(self):
        cache, roles = _full_team()

        plan = plan_team(cache, LevelCondition(element="ice", size=1), roles)

        assert (plan.R, plan.Y, plan.B) == ("进攻", "", "")
        assert plan.count == 1

    def test_size_two_keeps_r_and_b_when_y_empty(self):
        roles = {
            "进攻": role("Attacker", ice=100, generation=3),
            "辅助": role("Support", ice=100, generation=3),
        }
        cache = make_cache(("ice", "进攻", 1, 3), ("ice", "辅助", 2, 3))

        plan = plan_team(cache, LevelCondition(element="ice", size=2), roles)

        assert (plan.R, plan.Y, plan.B) == ("进攻", "", "辅助")
        assert plan.count == 2


class TestEdgeCases:
    def test_empty_cache_gives_invalid_plan(self):
        plan = plan_team(BoxCache(), LevelCondition())

        assert plan == TeamPlan()
        assert plan.is_valid() is False
        assert plan.count == 0

    def test_empty_role_table_skips_everything(self):
        cache, _ = _full_team()

        plan = plan_team(cache, LevelCondition(element="ice"), {})

        assert plan == TeamPlan()

    def test_unknown_role_is_skipped_and_logged(self, caplog):
        """角色表里没有的角色直接跳过（哪怕它代数最高），并留一条 debug 日志。"""
        roles = {"甲": role("Attacker", ice=100, generation=1)}
        cache = make_cache(("ice", "甲", 1, 3), ("ice", "神秘角色", 2, 3))
        caplog.set_level(logging.DEBUG)

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan.R == "甲"
        assert any(
            record.levelno == logging.DEBUG
            and "神秘角色" in record.getMessage()
            and "不在角色表" in record.getMessage()
            for record in caplog.records
        )

    def test_warns_when_no_r_slot(self, caplog):
        cache = make_cache(("ice", "神秘角色", 1, 3))
        caplog.set_level(logging.WARNING)

        plan = plan_team(cache, LevelCondition(element="ice"), {})

        assert plan.is_valid() is False
        assert any(
            "没有可用的 R 位" in record.getMessage() for record in caplog.records
        )

    def test_defaults_to_role_actions(self, monkeypatch):
        """不传 role_info 时用模块里的 ROLE_ACTIONS。"""
        monkeypatch.setattr(
            plan_team_module,
            "ROLE_ACTIONS",
            {"甲": role("Attacker", ice=100, generation=3)},
        )
        cache = make_cache(("ice", "甲", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"))

        assert plan.R == "甲"

    def test_explicit_none_also_uses_role_actions(self, monkeypatch):
        monkeypatch.setattr(
            plan_team_module,
            "ROLE_ACTIONS",
            {"甲": role("Attacker", ice=100, generation=3)},
        )
        cache = make_cache(("ice", "甲", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), None)

        assert plan.R == "甲"


class TestNoRecognizedRole:
    """缓存里有卡、但一个都认不出（OCR 读错名 / 新角色没登记）。

    这类缓存**不能**当"箱子里没人"处理，也不能"随便挑一张"——``plan_team`` 的
    做法是逐条跳过、最后给出无效计划，由调用方（PlanTeam）判失败。
    """

    def test_all_unknown_names_gives_invalid_plan(self, caplog):
        """三张卡全不认识：计划为空，并留一条「没有可用的 R 位」。"""
        roles = {"甲": role("Attacker", ice=100, generation=3)}
        cache = make_cache(
            ("ice", "疑似角色甲", 3, 3),
            ("ice", "疑似角色乙", 2, 3),
            ("fire", "疑似角色丙", 1, 3),
        )
        caplog.set_level(logging.WARNING)

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan == TeamPlan()
        assert plan.is_valid() is False
        assert plan.count == 0
        assert any(
            "没有可用的 R 位" in record.getMessage() for record in caplog.records
        )

    def test_unknown_names_are_not_used_as_fallback(self):
        """列表里明明有 3 张卡，也不能"随便挑一个"上场。"""
        cache = make_cache(("ice", "A", 1, 3), ("ice", "B", 2, 3), ("ice", "C", 3, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), {})

        assert (plan.R, plan.Y, plan.B) == ("", "", "")
        assert plan.names() == []
        assert plan.count == 0

    def test_unknown_trial_variant_is_also_skipped(self):
        """认不出的名字带 ``[试用]`` 后缀也一样跳过（先剥后缀再查表）。"""
        roles = {"甲": role("Attacker", ice=100, generation=3)}
        cache = make_cache(("ice", "疑似角色甲[试用]", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan == TeamPlan()

    def test_role_without_type_cannot_fill_any_slot(self):
        """角色在表里但缺 ``type``：三个位都取不到它，计划仍无效。"""
        roles = {"甲": {"name": "甲", "metadata": {"ice": 100, "generation": 3}}}
        cache = make_cache(("ice", "甲", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan == TeamPlan()

    def test_role_with_unknown_type_cannot_fill_any_slot(self):
        """``type`` 写错（如「破甲」）同样进不了任何位，不会退化成 R。"""
        roles = {"甲": role("破甲", ice=100, generation=3)}
        cache = make_cache(("ice", "甲", 1, 3))

        plan = plan_team(cache, LevelCondition(element="ice"), roles)

        assert plan == TeamPlan()

    def test_empty_element_lists_is_invalid_plan(self):
        """``{"ice": []}``：缓存对象存在但没有卡，等价于空缓存。"""
        cache = BoxCache(elements={"ice": []})

        plan = plan_team(cache, LevelCondition(element="ice"), {})

        assert plan.is_valid() is False
        assert plan.count == 0
