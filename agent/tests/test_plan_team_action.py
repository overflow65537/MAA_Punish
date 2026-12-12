"""PlanTeam 动作：把计划写进 attach 并按人数改链。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from action.basics.PlanTeamAction import (
    PlanTeam,
    build_patch,
    next_after,
    on_error_after,
)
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
    monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)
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
        assert "attach" not in patch.get("选人_Y", {})  # 空位不写名字

    def test_always_sets_three_nexts(self):
        patch = build_patch(TeamPlan(R="A"))

        assert patch["写色位_R"]["next"] == ["作战开始"]
        assert patch["写色位_Y"]["next"] == ["作战开始"]
        assert patch["写色位_B"]["next"] == ["作战开始"]


class TestOnErrorAfter:
    def test_b_present_keeps_blue_slot_exit(self):
        assert on_error_after(TeamPlan(R="A", Y="B", B="C")) == {
            "换人_Y": ["返回_为下一位"],
            "编入_Y": ["返回_为下一位"],
        }

    def test_b_absent_finishes_directly(self):
        """B 是空的：Y 换到没人了也不能去点空的蓝位，直接收场。"""
        on_error = on_error_after(TeamPlan(R="A", Y="B"))

        assert on_error["换人_Y"] == ["返回_收尾"]
        assert on_error["编入_Y"] == ["返回_收尾"]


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
                    Card(R_NAME),
                    Card(Y_NAME, cage=0),
                    Card(B_NAME),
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
        assert patch["计划队伍"]["attach"]["planned"] is True  # 自动模式的标记

    def test_cage_filter_uses_condition(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME, cage=0), Card(Y_NAME)]))
        context = FakeContext()

        result = PlanTeam().run(context, _argv({"element": "ice", "need_cage": True}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["选人_R"]["attach"]["pick"] == Y_NAME  # 逆冕次数用尽被过滤

    def test_size_limits_chain(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME), Card(Y_NAME)]))
        context = FakeContext()

        result = PlanTeam().run(context, _argv({"element": "ice", "size": 1}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["写色位_R"]["next"] == ["作战开始"]

    def test_element_comes_from_plan_node_attach(self, tmp_path, monkeypatch):
        """战区/囚笼的区域节点把 element 写在 ``计划队伍.attach`` 上。"""
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME), Card("里·超刻")]))
        context = FakeContext(
            node_data={"计划队伍": {"attach": {"element": "fire"}}}
        )

        result = PlanTeam().run(context, _argv())

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["选人_R"]["attach"]["pick"] == "里·超刻"  # 火属性分压过代数

    def test_need_cage_follows_selection_node_cage(self, tmp_path, monkeypatch):
        """节点 attach 默认是 need_cage:false，不能把默认值当成"用户不想过滤"。

        囚笼把 ``cage`` 写在选人节点上（区域节点 PPOverride），计划阶段要跟随它。
        """
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card(R_NAME, cage=0), Card(Y_NAME, cage=3)]))
        context = FakeContext(node_data={"选人_R": {"attach": {"cage": True}}})

        result = PlanTeam().run(context, _argv({"need_cage": False}))

        assert result.success is True
        patch = context.pipeline_overrides[-1]
        assert patch["选人_R"]["attach"]["pick"] == Y_NAME  # 逆冕次数用尽被过滤

    def test_cache_prefix_comes_from_uid_node(self, tmp_path, monkeypatch):
        """前缀只认 UID 模块写的数据节点，不看业务节点的 attach。"""
        seen: list[str | None] = []
        path = tmp_path / "main_box_cache.json"
        save(path, _cache_with([Card(R_NAME)]))
        monkeypatch.setattr(
            box_cache,
            "cache_path",
            lambda prefix=None: (seen.append(prefix), path)[1],
        )
        context = FakeContext(uid_prefix="main")

        result = PlanTeam().run(context, _argv({"element": "ice"}))

        assert result.success is True
        assert seen == ["main"]

    def test_prefix_on_business_node_is_ignored(self, tmp_path, monkeypatch):
        """业务节点自己写 cache_prefix 不算数：取不到就失败。"""
        seen: list[str | None] = []
        path = tmp_path / "main_box_cache.json"
        save(path, _cache_with([Card(R_NAME)]))
        monkeypatch.setattr(
            box_cache,
            "cache_path",
            lambda prefix=None: (seen.append(prefix), path)[1],
        )
        context = FakeContext(
            node_data={"选人_R": {"attach": {"cache_prefix": "main"}}},
            uid_prefix="",
        )

        result = PlanTeam().run(context, _argv({"element": "ice"}))

        assert result.success is False
        assert seen == []  # 根本没走到 cache_path

    def test_no_candidate_fails(self, tmp_path, monkeypatch):
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, BoxCache(elements={"fire": [Card("里·超刻")]}))
        context = FakeContext()

        # 关卡要冰属性，box 里只有火；元素分 0 仍可参与排序，所以这里应该成功
        result = PlanTeam().run(context, _argv({"element": "ice"}))
        assert result.success is True

        # 但 need_cage 把唯一候选过滤掉后就该失败
        context2 = FakeContext()
        save(path, BoxCache(elements={"ice": [Card(R_NAME, cage=0)]}))
        assert PlanTeam().run(context2, _argv({"need_cage": True})).success is False

    def test_no_recognized_role_fails_without_writing(self, tmp_path, monkeypatch):
        """缓存里有卡但全是认不出的名字：不写 pick、不打 planned 标记、不改链。

        这条很重要：``planned`` 是「本局允许自动换人」的唯一开关。计划失败却留下
        标记，会让后续 ``NextCandidate`` 以为可以换人，去操作一份没写过的名单。
        """
        path = _patch_cache(monkeypatch, tmp_path / "box_cache.json")
        save(path, _cache_with([Card("疑似角色甲"), Card("疑似角色乙")]))
        context = FakeContext()

        result = PlanTeam().run(context, _argv({"element": "ice"}))

        assert result.success is False
        assert context.pipeline_overrides == []
        assert context.get_node_data("计划队伍") is None
        assert context.get_node_data("选人_R") is None
