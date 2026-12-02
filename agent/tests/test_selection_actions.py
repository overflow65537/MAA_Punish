"""动作层的 run() 级测试：抓 NameError 这类"只在真机才炸"的问题。

上一轮的 bug：模块里的 `logger` 被替换成 `_log()` 之后，两处把 logger 当参数传的
地方还引用旧的 `logger`，真机抛 NameError 被框架吞成"成功"。这里直接跑 run()。
"""

from __future__ import annotations

import json
from types import SimpleNamespace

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
                cache=BoxCache(elements={"ice": [Card("露西亚·逆冕", 1)]}),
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


class TestSelectRoleRun:
    def test_success_writes_picked(self, monkeypatch):
        _stub_picker(monkeypatch, result=PickResult(True, "露西亚·逆冕"))
        context = FakeContext(node_data={"选人_R": {"attach": {"pick": "露西亚·逆冕"}}})

        result = SelectRole().run(context, _argv("选人_R"))

        assert result.success is True
        assert context.get_node_data("选人_R")["attach"]["picked"] == "露西亚·逆冕"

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

    def test_mastery_stays_in_all_tab(self, monkeypatch):
        assert self._run(monkeypatch, "@mastery_unfinished") == ""

    def test_named_pick_still_derives_element(self, monkeypatch):
        assert self._run(monkeypatch, "露西亚·逆冕") == "ice"
