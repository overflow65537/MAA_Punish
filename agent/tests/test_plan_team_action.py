"""PlanTeam 动作：把计划写进 attach 并按人数改链。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from action.basics.PlanTeamAction import PlanTeam, build_patch, next_after
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.types import Card, TeamPlan

from test_support.fakes import FakeContext

R_NAME, Y_NAME, B_NAME = "露西亚·逆冕", "神威·不落日", "布偶熊·骇影"


def _argv(param: dict | None = None, node_name: str = "计划队伍") -> SimpleNamespace:
    return SimpleNamespace(
        node_name=node_name,
        custom_action_param=json.dumps(param) if param else "",
    )


def _patch_cache(monkeypatch, path):
    monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
    return path


def _cache_with(cards: list[Card]) -> BoxCache:
    elements: dict[str, list[Card]] = {}
    for card in cards:
        element = "ice"
        elements.setdefault(element, []).append(card)
    return BoxCache(elements=elements)


class TestNextAfter:
    def test_three_people(self):
        assert next_after(TeamPlan(R="A", Y="B", B="C")) == {
            "写色位_R": "打开黄位_选人",
            "写色位_Y": "打开蓝位_选人",
            "写色位_B": "作战开始",
        }

    def test_two_people_r_y(self):
        result = next_after(TeamPlan(R="A", Y="B"))

        assert result["写色位_R"] == "打开黄位_选人"
        assert result["写色位_Y"] == "作战开始"

    def test_single_r(self):
        result = next_after(TeamPlan(R="A"))

        assert result["写色位_R"] == "作战开始"

    def test_hole_in_the_middle(self):
        """Y 空、B 有人：R 直接跳蓝位。"""
        result = next_after(TeamPlan(R="A", B="C"))

        assert result["写色位_R"] == "打开蓝位_选人"
        assert result["写色位_B"] == "作战开始"


class TestBuildPatch:
    def test_only_writes_non_empty_picks(self):
        patch = build_patch(TeamPlan(R="A", B="C"))

        assert patch["选人_R"]["attach"]["pick"] == "A"
        assert patch["选人_B"]["attach"]["pick"] == "C"
        assert "选人_Y" not in patch  # 空位不写名字

    def test_always_sets_three_nexts(self):
        patch = build_patch(TeamPlan(R="A"))

        assert patch["写色位_R"]["next"] == ["作战开始"]
        assert patch["写色位_Y"]["next"] == ["作战开始"]
        assert patch["写色位_B"]["next"] == ["作战开始"]


class TestRun:
    def test_empty_cache_fails(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        context = FakeContext()

        result = PlanTeam().run(context, _argv())

        assert result.success is False
        assert context.pipeline_overrides == []
        assert path.exists() is False

    def test_writes_plan_and_chain(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(
            path,
            _cache_with(
                [
                    Card(R_NAME, 1),
                    Card(Y_NAME, 2, cage=0),
                    Card(B_NAME, 3),
                ]
            ),
        )
        context = FakeContext()

        result = PlanTeam().run(context, _argv({"element": "ice"}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["选人_R"]["attach"]["pick"] == R_NAME
        assert patch["写色位_R"]["next"] == ["打开黄位_选人"]
        assert patch["写色位_Y"]["next"] == ["打开蓝位_选人"]
        assert patch["写色位_B"]["next"] == ["作战开始"]

    def test_cage_filter_uses_condition(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME, 1, cage=0), Card(Y_NAME, 2)]))
        context = FakeContext()

        result = PlanTeam().run(context, _argv({"element": "ice", "need_cage": True}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["选人_R"]["attach"]["pick"] == Y_NAME  # 逆冕次数用尽被过滤

    def test_size_limits_chain(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME, 1), Card(Y_NAME, 2)]))
        context = FakeContext()

        result = PlanTeam().run(context, _argv({"element": "ice", "size": 1}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["写色位_R"]["next"] == ["作战开始"]

    def test_legacy_element_bridge(self, tmp_path, monkeypatch):
        """区域节点仍把 need_element 写在旧节点上，动作要能读到。"""
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME, 1)]))
        context = FakeContext(
            node_data={"选择角色程序": {"attach": {"need_element": "ice"}}}
        )

        result = PlanTeam().run(context, _argv())

        assert result.success is True

    def test_explicit_false_need_cage_does_not_block_legacy_bridge(self, tmp_path, monkeypatch):
        """节点 attach 默认是 need_cage:false，不能把这个默认值当成"用户不想过滤"。"""
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME, 1, cage=0), Card(Y_NAME, 2, cage=3)]))
        context = FakeContext(
            node_data={"选择角色程序": {"attach": {"cage": True}}}
        )

        result = PlanTeam().run(context, _argv({"need_cage": False}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["选人_R"]["attach"]["pick"] == Y_NAME  # 逆冕次数用尽被过滤

    def test_no_candidate_fails(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, BoxCache(elements={"fire": [Card("里·超刻", 1)]}))
        context = FakeContext()

        # 关卡要冰属性，box 里只有火；元素分 0 仍可参与排序，所以这里应该成功
        result = PlanTeam().run(context, _argv({"element": "ice"}))
        assert result.success is True

        # 但 need_cage 把唯一候选过滤掉后就该失败
        context2 = FakeContext()
        save(path, BoxCache(elements={"ice": [Card(R_NAME, 1, cage=0)]}))
        assert PlanTeam().run(context2, _argv({"need_cage": True})).success is False
