"""SelectRole 的参数解析与"点中即清"次数（R9）。

- attach 优先，pick 允许字符串/单元素数组；
- ``cage: true`` 时点中即把该角色在 box 缓存里的剩余次数写 0（本体/试用同一张卡）。
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

from action.basics.SelectRole import SelectRole, normalize_pick, resolve_params
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache, save
from action.basics.selection.pick_role import PickResult
from action.basics.selection.types import Card

from test_support.fakes import FakeContext

LOGGER_NAME = "action.basics.SelectRole"
R_NAME = "露西亚·逆冕"


def _argv(node_name: str = "选人_R", param: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        node_name=node_name,
        custom_action_param=json.dumps(param) if param is not None else "",
    )


class TestNormalizePick:
    def test_string(self):
        assert normalize_pick("  露西亚·逆冕 ") == "露西亚·逆冕"

    def test_single_element_list(self):
        assert normalize_pick(["布偶熊·骇影"]) == "布偶熊·骇影"

    def test_multi_element_list_takes_first(self):
        assert normalize_pick(["A", "B"]) == "A"

    def test_empty_values(self):
        assert normalize_pick("") == ""
        assert normalize_pick([]) == ""
        assert normalize_pick(None) == ""
        assert normalize_pick(123) == ""

    def test_list_with_junk(self):
        assert normalize_pick([None, "  ", "C"]) == "C"


class TestResolveParams:
    def test_attach_wins_over_param(self):
        context = FakeContext(
            node_data={"选人_R": {"attach": {"pick": "attach名", "element": "ice"}}}
        )
        argv = _argv(param={"pick": "param名", "max_pages": 3})

        params = resolve_params(context, argv)

        assert params["pick"] == "attach名"
        assert params["element"] == "ice"
        assert params["max_pages"] == 3  # 只在 param 里，保留

    def test_missing_attach_falls_back_to_param(self):
        context = FakeContext(node_data={})
        argv = _argv(param={"pick": "param名"})

        assert resolve_params(context, argv)["pick"] == "param名"

    def test_broken_json_does_not_crash(self):
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "A"}}})
        argv = SimpleNamespace(node_name="选人_R", custom_action_param="{oops")

        assert resolve_params(context, argv)["pick"] == "A"

    def test_empty_all(self):
        context = FakeContext(node_data={})
        argv = _argv(param=None)

        assert resolve_params(context, argv) == {}


# -- 预检读数的回写（不再点中即清） -------------------------------------------
# 扣次数已经挪到「战斗结束/保存分数」（见 ConsumeCage），这里只负责把预检读到的
# 实测值写回缓存；不写预测值，所以不会出现"编入失败却把次数清零"。


def _cache(tmp_path, elements: dict[str, list[Card]]):
    path = tmp_path / "box_cache.json"
    save(path, BoxCache(elements=elements))
    return path


class TestWritebackCage:
    def test_does_nothing_when_cage_is_off(self, monkeypatch):
        touched: list[str | None] = []
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None, **kw: touched.append(prefix)
        )

        SelectRole._writeback_cage(
            FakeContext(), {}, PickResult(True, R_NAME, observed={R_NAME: 0})
        )

        assert touched == []

    def test_does_nothing_without_observations(self, monkeypatch):
        touched: list[str | None] = []
        monkeypatch.setattr(
            box_cache, "cache_path", lambda prefix=None, **kw: touched.append(prefix)
        )

        SelectRole._writeback_cage(
            FakeContext(), {"cage": True}, PickResult(True, R_NAME)
        )

        assert touched == []

    def test_writes_measured_count(self, tmp_path, monkeypatch):
        path = _cache(tmp_path, {"ice": [Card(R_NAME, cage=3)]})
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)

        SelectRole._writeback_cage(
            FakeContext(),
            {"cage": True},
            PickResult(True, "", observed={R_NAME: 0}),
        )

        assert box_cache.load(path).find(R_NAME).cage == 0

    def test_does_not_zero_the_picked_role(self, tmp_path, monkeypatch):
        """选中的角色不再被清零——那一步现在归「战斗结束」。"""
        path = _cache(tmp_path, {"ice": [Card(R_NAME, cage=3)]})
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)

        SelectRole._writeback_cage(
            FakeContext(), {"cage": True}, PickResult(True, R_NAME)
        )

        assert box_cache.load(path).find(R_NAME).cage == 3

    def test_uses_cache_prefix_of_the_account(self, tmp_path, monkeypatch):
        seen: list[str | None] = []
        path = _cache(tmp_path, {"ice": [Card(R_NAME, cage=3)]})
        monkeypatch.setattr(
            box_cache,
            "cache_path",
            lambda prefix=None, **kw: (seen.append(prefix), path)[1],
        )

        SelectRole._writeback_cage(
            FakeContext(),
            {"cage": True, "cache_prefix": "main"},
            PickResult(True, "", observed={R_NAME: 2}),
        )

        assert seen == ["main"]
        assert box_cache.load(path).find(R_NAME).cage == 2

    def test_role_missing_from_cache_is_ignored(self, tmp_path, monkeypatch):
        path = _cache(tmp_path, {"fire": [Card("里·超刻", cage=3)]})
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None, **kw: path)

        SelectRole._writeback_cage(
            FakeContext(),
            {"cage": True},
            PickResult(True, "", observed={R_NAME: 0}),
        )

        assert box_cache.load(path).find("里·超刻").cage == 3  # 其它角色不受影响
        assert box_cache.load(path).find(R_NAME) is None
