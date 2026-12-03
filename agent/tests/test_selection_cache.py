"""P1 数据契约：Card / TeamPlan / LevelCondition / BoxCache。"""

from __future__ import annotations

import json

import pytest

from action.basics.selection.cache import (
    BoxCache,
    DEFAULT_CAGE,
    cache_path,
    from_legacy_focus,
    load,
    save,
)
from action.basics.selection.types import (
    Card,
    LevelCondition,
    TeamPlan,
    base_name,
    templates_for,
)


class TestCard:
    def test_rejects_empty_name(self):
        with pytest.raises(ValueError):
            Card(name="", id=1)

    def test_rejects_zero_id(self):
        with pytest.raises(ValueError):
            Card(name="露西亚·逆冕", id=0)

    def test_rejects_negative_cage(self):
        with pytest.raises(ValueError):
            Card(name="露西亚·逆冕", id=1, cage=-1)

    def test_trial_variant_shares_base_name(self):
        owned = Card(name="布偶熊·骇影", id=1)
        trial = Card(name="布偶熊·骇影[试用]", id=2)

        assert owned.base_name == trial.base_name
        assert owned.is_trial is False
        assert trial.is_trial is True


class TestTeamPlan:
    def test_empty_plan_is_invalid(self):
        assert TeamPlan().is_valid() is False
        assert TeamPlan().count == 0

    def test_attacker_only_is_valid(self):
        plan = TeamPlan(R="露西亚·逆冕")

        assert plan.is_valid() is True
        assert plan.count == 1
        assert plan.filled() == ("R",)
        assert plan.names() == ["露西亚·逆冕"]

    def test_rejects_same_role_in_two_slots(self):
        with pytest.raises(ValueError):
            TeamPlan(R="布偶熊·骇影", Y="布偶熊·骇影")

    def test_trial_copy_counts_as_same_role(self):
        with pytest.raises(ValueError):
            TeamPlan(R="布偶熊·骇影", B="布偶熊·骇影[试用]")

    def test_filled_keeps_color_order(self):
        plan = TeamPlan(R="A", Y="B", B="C")

        assert plan.filled() == ("R", "Y", "B")
        assert plan.count == 3

    def test_hole_in_middle_is_allowed(self):
        """Y 空、B 有人：类型缺失时允许留空（R16）。"""
        plan = TeamPlan(R="A", B="C")

        assert plan.count == 2
        assert plan.filled() == ("R", "B")

    def test_slot_rejects_unknown_color(self):
        with pytest.raises(KeyError):
            TeamPlan(R="A").slot("G")


class TestLevelCondition:
    def test_defaults(self):
        cond = LevelCondition()

        assert cond.element == ""
        assert cond.need_cage is False
        assert cond.size == 3

    def test_rejects_unknown_element(self):
        with pytest.raises(ValueError):
            LevelCondition(element="wind")

    def test_rejects_bad_size(self):
        with pytest.raises(ValueError):
            LevelCondition(size=4)


class TestBoxCache:
    def _cache(self) -> BoxCache:
        return BoxCache(
            elements={
                "ice": [Card("露西亚·逆冕", 1), Card("比安卡·深痕", 2)],
                "fire": [Card("里·超刻", 1)],
            }
        )

    def test_find_across_elements(self):
        cache = self._cache()

        assert cache.find("比安卡·深痕").id == 2
        assert cache.find("里·超刻").id == 1
        assert cache.find("不存在") is None

    def test_find_restricted_to_element(self):
        cache = self._cache()

        assert cache.find("里·超刻", element="ice") is None

    def test_find_accepts_trial_name(self):
        cache = BoxCache(elements={"ice": [Card("布偶熊·骇影[试用]", 1)]})

        assert cache.find("布偶熊·骇影").is_trial is True

    def test_set_cage_updates_owned_and_trial(self):
        cache = BoxCache(
            elements={"ice": [Card("布偶熊·骇影", 1), Card("布偶熊·骇影[试用]", 2)]}
        )

        assert cache.set_cage("布偶熊·骇影", 0) is True
        assert [c.cage for c in cache.cards("ice")] == [0, 0]

    def test_round_trip(self):
        cache = self._cache()

        restored = BoxCache.from_dict(cache.to_dict())

        assert restored.to_dict() == cache.to_dict()

    def test_from_dict_drops_unknown_element_and_bad_cards(self):
        raw = {
            "elements": {
                "ice": [
                    {"name": "A", "id": 1},
                    {"name": "", "id": 2},
                    {"name": "B", "id": 0},
                    {"name": "A", "id": 1},
                ],
                "wind": [{"name": "C", "id": 1}],
            }
        }

        cache = BoxCache.from_dict(raw)

        assert list(cache.elements) == ["ice"]
        assert [c.name for c in cache.cards("ice")] == ["A"]

    def test_from_dict_sorts_by_id(self):
        raw = {"elements": {"ice": [{"name": "B", "id": 2}, {"name": "A", "id": 1}]}}

        cache = BoxCache.from_dict(raw)

        assert [c.id for c in cache.cards("ice")] == [1, 2]

    def test_from_dict_tolerates_garbage(self):
        assert BoxCache.from_dict(None).is_empty is True
        assert BoxCache.from_dict({}).is_empty is True
        assert BoxCache.from_dict({"elements": []}).is_empty is True


class TestCacheIo:
    def test_save_then_load(self, tmp_path):
        path = tmp_path / "box_cache.json"
        cache = BoxCache(elements={"ice": [Card("A", 1)]}, cache_prefix="账号1")

        save(path, cache)
        restored = load(path)

        assert restored.cache_prefix == "账号1"
        assert restored.find("A") is not None
        assert restored.scanned_at  # save 时补上时间

    def test_load_missing_file_returns_empty(self, tmp_path):
        assert load(tmp_path / "nope.json").is_empty is True

    def test_load_corrupt_file_returns_empty(self, tmp_path):
        path = tmp_path / "bad.json"
        path.write_text("{not json", encoding="utf-8")

        assert load(path).is_empty is True

    def test_cache_path_has_prefix(self):
        assert cache_path().name == "box_cache.json"
        assert cache_path("账号1").name == "账号1_box_cache.json"
        assert cache_path("账/号").name == "账号_box_cache.json"


class TestPower:
    """战力是"位置键"（#186）：扫描时读、选人时用来判方向。"""

    def test_card_accepts_power(self):
        assert Card("露西亚·逆冕", 1, power=7254).power == 7254
        assert Card("露西亚·逆冕", 1).power is None

    def test_rejects_non_positive_power(self):
        with pytest.raises(ValueError):
            Card("露西亚·逆冕", 1, power=0)

    def test_round_trip(self, tmp_path):
        path = tmp_path / "box_cache.json"
        save(path, BoxCache(elements={"ice": [Card("露西亚·逆冕", 1, power=7254)]}))

        assert load(path).find("露西亚·逆冕").power == 7254

    def test_old_files_without_power_are_still_readable(self, tmp_path):
        path = tmp_path / "box_cache.json"
        path.write_text(
            json.dumps(
                {"version": 2, "elements": {"ice": [{"name": "露西亚·逆冕", "id": 1, "cage": 2}]}}
            ),
            encoding="utf-8",
        )

        card = load(path).find("露西亚·逆冕")

        assert card.power is None
        assert card.cage == 2

    def test_set_cage_keeps_power(self):
        cache = BoxCache(elements={"ice": [Card("露西亚·逆冕", 1, power=7254)]})

        cache.set_cage("露西亚·逆冕", 0)

        card = cache.find("露西亚·逆冕")
        assert card.cage == 0
        assert card.power == 7254

    def test_set_power(self):
        cache = BoxCache(elements={"ice": [Card("露西亚·逆冕", 1)]})

        assert cache.set_power("露西亚·逆冕", 7000) is True

        assert cache.find("露西亚·逆冕").power == 7000


class TestLegacyMigration:
    def test_assigns_per_element_ids_in_scan_order(self):
        focus = {
            "露西亚·逆冕": {"cage": 0},
            "里·超刻": {},
            "比安卡·深痕": {"cage": 2},
            "布偶熊·骇影[试用]": {},
        }
        element_map = {
            "露西亚·逆冕": "ice",
            "里·超刻": "fire",
            "比安卡·深痕": "ice",
            "布偶熊·骇影": "dark",
        }

        cache = from_legacy_focus(focus, lambda n: element_map.get(base_name(n), ""))

        assert [(c.name, c.id) for c in cache.cards("ice")] == [
            ("露西亚·逆冕", 1),
            ("比安卡·深痕", 2),
        ]
        assert [c.id for c in cache.cards("fire")] == [1]
        assert [c.id for c in cache.cards("dark")] == [1]

    def test_skips_roles_outside_the_table(self):
        focus = {"未知角色": {}, "露西亚·逆冕": {}}

        cache = from_legacy_focus(
            focus, lambda n: "ice" if n == "露西亚·逆冕" else ""
        )

        assert [c.name for c in cache.cards("ice")] == ["露西亚·逆冕"]

    def test_missing_cage_falls_back_to_default(self):
        cache = from_legacy_focus({"A": {}}, lambda n: "ice")

        assert cache.find("A").cage == DEFAULT_CAGE

    def test_bad_cage_value_falls_back(self):
        cache = from_legacy_focus({"A": {"cage": "x"}}, lambda n: "ice")

        assert cache.find("A").cage == DEFAULT_CAGE

    def test_empty_focus_gives_empty_cache(self):
        assert from_legacy_focus({}, lambda n: "ice").is_empty is True


class TestTemplatesFor:
    ROLE = {
        "template": [
            "人物索引/露娜/终焉/终焉.png",
            "人物索引/露娜/终焉/终焉_终解.png",
            "人物索引/露娜/终焉/矩阵_终焉.png",
        ]
    }

    def test_normal_screen_excludes_matrix(self):
        assert templates_for(self.ROLE, matrix=False) == [
            "人物索引/露娜/终焉/终焉.png",
            "人物索引/露娜/终焉/终焉_终解.png",
        ]

    def test_matrix_screen_only_matrix(self):
        assert templates_for(self.ROLE, matrix=True) == [
            "人物索引/露娜/终焉/矩阵_终焉.png"
        ]

    def test_no_fallback_in_matrix_mode(self):
        """矩阵里没有矩阵模板的角色就是认不出来，不拿普通模板兜底。"""
        role = {"template": ["a.png", "b.png"]}

        assert templates_for(role, matrix=True) == []

    def test_no_fallback_in_normal_mode(self):
        role = {"template": ["矩阵_a.png"]}

        assert templates_for(role, matrix=False) == []

    def test_empty_role(self):
        assert templates_for({}) == []
