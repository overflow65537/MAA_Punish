"""动作层的 run() 级测试：抓 NameError 这类"只在真机才炸"的问题。

上一轮的 bug：模块里的 `logger` 被替换成 `_log()` 之后，两处把 logger 当参数传的
地方还引用旧的 `logger`，真机抛 NameError 被框架吞成"成功"。这里直接跑 run()。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from action.basics.ScanRoles import ScanRoles
from action.basics.SelectRole import SelectRole
from action.basics.selection import cache as box_cache
from action.basics.selection.cache import BoxCache
from action.basics.selection.pick_role import PickResult
from action.basics.selection.scan_roles import ScanResult
from action.basics.selection.types import Card

from test_support.fakes import FakeContext


def _argv(node_name: str, param: dict | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        node_name=node_name,
        custom_action_param=json.dumps(param) if param else "",
    )


def _stub_scanner(monkeypatch, *, result=None, exc=None):
    class Stub:
        def __init__(self, *args, **kwargs):
            pass

        def scan(self, request):
            if exc is not None:
                raise exc
            return result

    monkeypatch.setattr("action.basics.ScanRoles.RoleScanner", Stub)


def _stub_picker(monkeypatch, *, result=None, exc=None):
    class Stub:
        def __init__(self, *args, **kwargs):
            pass

        def pick(self, request):
            if exc is not None:
                raise exc
            return result

    monkeypatch.setattr("action.basics.SelectRole.RolePicker", Stub)


class TestScanRolesRun:
    def _patch_path(self, monkeypatch, tmp_path):
        path = tmp_path / "box_cache.json"
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
        return path

    def test_success_writes_cache(self, monkeypatch, tmp_path):
        path = self._patch_path(monkeypatch, tmp_path)
        _stub_scanner(
            monkeypatch,
            result=ScanResult(
                cache=BoxCache(elements={"ice": [Card("露西亚·逆冕")]}),
                pages=1,
                cards=1,
            ),
        )

        result = ScanRoles().run(FakeContext(), _argv("扫描角色"))

        assert result.success is True
        assert path.exists() is True
        assert box_cache.load(path).find("露西亚·逆冕") is not None

    def test_empty_scan_fails_without_writing(self, monkeypatch, tmp_path):
        path = self._patch_path(monkeypatch, tmp_path)
        _stub_scanner(monkeypatch, result=ScanResult())

        result = ScanRoles().run(FakeContext(), _argv("扫描角色"))

        assert result.success is False
        assert path.exists() is False

    def test_exception_becomes_failure(self, monkeypatch, tmp_path):
        """框架会把异常吞成成功，这里必须自己兜住。"""
        self._patch_path(monkeypatch, tmp_path)
        _stub_scanner(monkeypatch, exc=NameError("logger"))

        result = ScanRoles().run(FakeContext(), _argv("扫描角色"))

        assert result.success is False

    def _capture(self, monkeypatch, holder: dict, tmp_path):
        self._patch_path(monkeypatch, tmp_path)

        class Stub:
            def __init__(self, *args, **kwargs):
                pass

            def scan(self, request):
                holder["request"] = request
                return ScanResult(cache=BoxCache(elements={"ice": [Card("A")]}), pages=1, cards=1)

        monkeypatch.setattr("action.basics.ScanRoles.RoleScanner", Stub)

    def test_read_cage_follows_selection_node(self, monkeypatch, tmp_path):
        """囚笼把 cage 写在选人节点上，扫描要跟着读次数点。"""
        holder: dict = {}
        self._capture(monkeypatch, holder, tmp_path)
        context = FakeContext(node_data={"选人_R": {"attach": {"cage": True}}})

        ScanRoles().run(context, _argv("扫描角色"))

        assert holder["request"].read_cage is True

    def test_read_cage_off_without_cage_flag(self, monkeypatch, tmp_path):
        holder: dict = {}
        self._capture(monkeypatch, holder, tmp_path)

        ScanRoles().run(FakeContext(), _argv("扫描角色"))

        assert holder["request"].read_cage is False

    @pytest.mark.parametrize(("attach", "expected"), [({"restore_top": False}, False), ({}, True)])
    def test_restore_top_is_passed_through(self, monkeypatch, tmp_path, attach, expected):
        """扫描完是否回顶由 attach 决定；节点里写的是 false，就必须真的是 false。"""
        holder: dict = {}
        self._capture(monkeypatch, holder, tmp_path)
        context = FakeContext(node_data={"扫描角色": {"attach": dict(attach)}})

        ScanRoles().run(context, _argv("扫描角色"))

        assert holder["request"].restore_top is expected


class TestSelectRoleRun:
    def test_success_writes_picked(self, monkeypatch):
        _stub_picker(monkeypatch, result=PickResult(True, "露西亚·逆冕"))
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        result = SelectRole().run(context, _argv("选人_R"))

        assert result.success is True
        assert context.get_node_data("选人_R")["attach"]["picked"] == "露西亚·逆冕"

    def test_matrix_pick_writes_combat_roster(self, monkeypatch):
        """矩阵（肉鸽 3）：卡面识别出的身份直接落账战斗色位，不等队伍调整页再认一次。"""
        from action.combat.core.team import TEAM_ROSTER_NODE

        _stub_picker(monkeypatch, result=PickResult(True, "拉弥亚·深谣"))
        context = FakeContext(
            node_data={"选择角色程序_矩阵循生": {"attach": {"pick": "@mastery_unfinished"}}}
        )

        result = SelectRole().run(
            context, _argv("选择角色程序_矩阵循生", {"matrix": True})
        )

        assert result.success is True
        attach = context.get_node_data(TEAM_ROSTER_NODE)["attach"]
        assert attach["R"]
        assert attach["names"]["R"] == "拉弥亚·深谣"
        assert attach["B"] == "" and attach["Y"] == ""
        assert attach["source"] == "select"

    def test_non_matrix_pick_does_not_touch_roster(self, monkeypatch):
        """普通选人链不写战斗色位：那条链仍然由编队读取决定。"""
        from action.combat.core.team import TEAM_ROSTER_NODE

        _stub_picker(monkeypatch, result=PickResult(True, "露西亚·逆冕"))
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        SelectRole().run(context, _argv("选人_R"))

        assert TEAM_ROSTER_NODE not in context.node_data

    def test_failure_distinguishes_exhausted_cage(self, monkeypatch, caplog):
        """次数用尽也要打"未找到"吗？不——日志要能区分开来。"""
        import logging as _logging

        _stub_picker(
            monkeypatch,
            result=PickResult(False, observed={"露西亚·逆冕": 0}),
        )
        context = FakeContext(
            node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕", "cage": True}}}
        )

        with caplog.at_level(_logging.ERROR, logger="action.basics.SelectRole"):
            SelectRole().run(context, _argv("选人_R"))

        assert "次数已用尽" in caplog.text

    def test_not_found_fails(self, monkeypatch):
        _stub_picker(monkeypatch, result=PickResult(False))
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        result = SelectRole().run(context, _argv("选人_R"))

        assert result.success is False

    def test_empty_pick_fails_before_picking(self, monkeypatch):
        _stub_picker(monkeypatch, result=PickResult(True, "x"))

        result = SelectRole().run(FakeContext(), _argv("选人_R"))

        assert result.success is False

    def test_exception_becomes_failure(self, monkeypatch):
        _stub_picker(monkeypatch, exc=NameError("logger"))
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        result = SelectRole().run(context, _argv("选人_R"))

        assert result.success is False

    def test_element_derived_from_metadata(self, monkeypatch):
        seen = {}

        class Stub:
            def __init__(self, *args, **kwargs):
                pass

            def pick(self, request):
                seen["element"] = request.element
                return PickResult(True, request.target)

        monkeypatch.setattr("action.basics.SelectRole.RolePicker", Stub)
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        SelectRole().run(context, _argv("选人_R"))

        assert seen["element"] == "ice"

    def test_pick_does_not_zero_cage(self, monkeypatch, tmp_path):
        """点中不清零：次数只在「战斗结束/保存分数」那一刻扣（真机口径）。"""
        path = tmp_path / "box_cache.json"
        from action.basics.selection.cache import save

        save(path, BoxCache(elements={"ice": [Card("露西亚·逆冕", cage=3)]}))
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
        _stub_picker(monkeypatch, result=PickResult(True, "露西亚·逆冕"))
        context = FakeContext(
            node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕", "cage": True}}}
        )

        result = SelectRole().run(context, _argv("选人_R"))

        assert result.success is True
        assert box_cache.load(path).find("露西亚·逆冕").cage == 3

    def test_pick_writes_back_measured_cage(self, monkeypatch, tmp_path):
        """预检读到的实测值要回写（预检跳过的人通常读到 0）。"""
        path = tmp_path / "box_cache.json"
        from action.basics.selection.cache import save

        save(path, BoxCache(elements={"ice": [Card("露西亚·逆冕", cage=3)]}))
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
        _stub_picker(
            monkeypatch,
            result=PickResult(True, "", observed={"露西亚·逆冕": 0}),
        )
        context = FakeContext(
            node_data={"选人_R": {"attach": {"pick": "@max_power", "cage": True}}}
        )

        result = SelectRole().run(context, _argv("选人_R"))

        assert result.success is True
        assert box_cache.load(path).find("露西亚·逆冕").cage == 0


class TestTargetPower:
    def test_passes_cached_power_to_picker(self, monkeypatch, tmp_path):
        from action.basics.selection.cache import save

        path = tmp_path / "box_cache.json"
        save(path, BoxCache(elements={"ice": [Card("露西亚·逆冕", power=7254)]}))
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
        seen: dict = {}

        class Stub:
            def __init__(self, *args, **kwargs):
                pass

            def pick(self, request):
                seen["power"] = request.power
                return PickResult(True, request.target)

        monkeypatch.setattr("action.basics.SelectRole.RolePicker", Stub)
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        SelectRole().run(context, _argv("选人_R"))

        assert seen["power"] == 7254

    def test_matrix_needs_no_power(self, monkeypatch, tmp_path):
        from action.basics.selection.cache import save

        path = tmp_path / "box_cache.json"
        save(path, BoxCache(elements={"ice": [Card("露西亚·逆冕", power=7254)]}))
        monkeypatch.setattr(box_cache, "cache_path", lambda prefix=None: path)
        seen: dict = {}

        class Stub:
            def __init__(self, *args, **kwargs):
                pass

            def pick(self, request):
                seen["power"] = request.power
                return PickResult(True, "")

        monkeypatch.setattr("action.basics.SelectRole.RolePicker", Stub)
        context = FakeContext(
            node_data={
                "选人_R": {
                    "attach": {"pick": "露西亚·逆冕", "matrix": True, "element": "ice"}
                }
            }
        )

        SelectRole().run(context, _argv("选人_R"))

        assert seen["power"] is None


class TestStrategyDoesNotSwitchTab:
    def _run(self, monkeypatch, target):
        seen = {}

        class Stub:
            def __init__(self, *args, **kwargs):
                pass

            def pick(self, request):
                seen["element"] = request.element
                return PickResult(True, "某人")

        monkeypatch.setattr("action.basics.SelectRole.RolePicker", Stub)
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": target}}})
        SelectRole().run(context, _argv("选人_R"))
        return seen["element"]

    def test_max_power_stays_in_all_tab(self, monkeypatch):
        assert self._run(monkeypatch, "@max_power") == ""

    def test_weight_stays_in_all_tab(self, monkeypatch):
        assert self._run(monkeypatch, "@weight") == ""

    def test_mastery_stays_in_all_tab(self, monkeypatch):
        assert self._run(monkeypatch, "@mastery_unfinished") == ""

    def test_named_pick_still_derives_element(self, monkeypatch):
        assert self._run(monkeypatch, "露西亚·逆冕") == "ice"
