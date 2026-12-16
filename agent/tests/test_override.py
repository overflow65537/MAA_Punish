"""Override：把 ``param.patch`` 合进 pipeline，默认任务级、``resource`` 切 Resource 级。

必须钉死的行为：
- 默认走 ``context.override_pipeline``（随任务消失），``resource: true`` 才碰 Resource；
- 任何错配（旧平铺写法、认不出的顶层字段、认不出的节点字段）**直接失败**，不静默应用；
- 空 patch 是合法空操作，不碰任何作用域；
- 失败走 ``success=False``，交给节点的 ``on_error``，不抛异常。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

import pytest

from action.basics.Override import (
    ACTION_NAME,
    NODE_FIELDS,
    Override,
    OverrideError,
    parse_param,
)
from test_support.fakes import FakeContext


@dataclass
class _Arg:
    node_name: str = "检查A区"
    custom_action_param: str = ""


def _run(ctx: FakeContext, param) -> object:
    raw = param if isinstance(param, str) else json.dumps(param)
    return Override().run(ctx, _Arg(custom_action_param=raw))


class TestScope:
    def test_default_is_task_scope(self):
        ctx = FakeContext()

        result = _run(ctx, {"patch": {"战斗队伍色位": {"attach": {"R": ""}}}})

        assert result.success is True
        assert ctx.pipeline_overrides[-1] == {"战斗队伍色位": {"attach": {"R": ""}}}
        assert ctx.tasker.resource.overrides == []

    def test_resource_flag_goes_to_resource(self):
        ctx = FakeContext()

        result = _run(ctx, {"patch": {"检查UID": {"enabled": False}}, "resource": True})

        assert result.success is True
        assert ctx.tasker.resource.overrides[-1] == {"检查UID": {"enabled": False}}
        assert ctx.pipeline_overrides == []

    def test_empty_patch_fails(self):
        """空 patch 什么也不做，是死配置：宁可失败也不留下一个悄悄空转的动作。"""
        for param in ({}, {"patch": {}}, {"patch": {}, "resource": True}):
            ctx = FakeContext()
            assert _run(ctx, param).success is False
            assert ctx.pipeline_overrides == []
            assert ctx.tasker.resource.overrides == []

    def test_missing_param_fails(self):
        """节点没写 custom_action_param 时框架传的是字符串 "null"。"""
        ctx = FakeContext()

        assert Override().run(ctx, _Arg(custom_action_param="null")).success is False
        assert ctx.pipeline_overrides == []

    def test_patch_reaches_node_data(self):
        ctx = FakeContext()

        _run(ctx, {"patch": {"战斗队伍色位": {"attach": {"R": "", "source": ""}}}})

        # attach 按 key 合并：只写到的键变，没写到的保留
        assert ctx.node_data["战斗队伍色位"]["attach"] == {"R": "", "source": ""}


class TestMisconfiguration:
    def _assert_rejected(self, param) -> None:
        ctx = FakeContext()
        result = _run(ctx, param)
        assert result.success is False
        assert ctx.pipeline_overrides == [], "错配必须一个字段都不应用"
        assert ctx.tasker.resource.overrides == []

    def test_legacy_flat_shape_fails(self):
        """旧写法：节点名直接平铺在 custom_action_param 里。"""
        self._assert_rejected({"检查A区": {"enabled": False}})

    def test_unknown_param_key_fails(self):
        self._assert_rejected({"patch": {}, "force": True})

    def test_flat_recognition_field_is_passed_through(self):
        """``expected`` 在 v1 里就是节点根上的键，不算认不出的字段。

        它改不到 v2 写的节点，是"死字段"而不是"错配"——静态错配交给
        ``tools/ci/check_override_scope.py``，这里不拦（拦了会让这类存量补丁直接断链）。
        """
        ctx = FakeContext()

        result = _run(ctx, {"patch": {"选择预设": {"expected": "^{编队名}$"}}})

        assert result.success is True
        assert ctx.pipeline_overrides[-1] == {"选择预设": {"expected": "^{编队名}$"}}

    def test_nested_v2_shape_passes(self):
        ctx = FakeContext()

        result = _run(
            ctx,
            {"patch": {"选择预设": {"recognition": {"param": {"expected": "x"}}}}},
        )

        assert result.success is True
        assert ctx.pipeline_overrides[-1]["选择预设"]["recognition"]["param"][
            "expected"
        ] == "x"

    def test_patch_value_must_be_node_object(self):
        self._assert_rejected({"patch": {"检查UID": True}})

    def test_patch_key_must_be_node_name(self):
        self._assert_rejected({"patch": {"": {"enabled": False}}})

    def test_resource_must_be_bool(self):
        self._assert_rejected({"patch": {"检查UID": {"enabled": False}}, "resource": "true"})

    def test_bad_json_fails(self):
        self._assert_rejected("not json")

    def test_param_must_be_object(self):
        self._assert_rejected([1, 2])

    def test_unknown_top_level_key_fails(self):
        self._assert_rejected({"patch": {"节点": {"parameters": {"x": 1}}}})

    def test_mixed_v1_v2_fails(self):
        """同一个节点里既有 recognition 对象、又有平铺的 expected，平铺那份是死字段。"""
        self._assert_rejected(
            {
                "patch": {
                    "节点": {
                        "recognition": {"param": {"roi": [0, 0, 10, 10]}},
                        "expected": "x",
                    }
                }
            }
        )

    def test_mixed_v1_v2_action_fails(self):
        self._assert_rejected(
            {"patch": {"节点": {"action": {"type": "Click"}, "target": [1, 2]}}}
        )

    def test_pure_v1_node_is_allowed(self):
        """整份都用 v1 平铺写法是合法的（MaaFramework 两种写法都收）。"""
        ctx = FakeContext()

        result = _run(ctx, {"patch": {"节点": {"expected": "x", "roi": [0, 0, 10, 10]}}})

        assert result.success is True

    def test_empty_override_object_is_allowed(self):
        """``{"Override": {}}`` 是 MaaFramework Override() 的合法写法。"""
        ctx = FakeContext()

        result = _run(ctx, {"patch": {"节点": {"Override": {}}}})

        assert result.success is True


class TestActionName:
    def test_registered_name(self):
        """注册名与 pipeline 里写的一致，import 处也对得上。"""
        assert ACTION_NAME == "Override"

    def test_node_fields_cover_the_ones_in_use(self):
        """真实 pipeline 用到过的顶层字段都得在名单里，否则重构会被自己的检查拦下。"""
        for field in ("enabled", "recognition", "action", "attach", "next", "timeout"):
            assert field in NODE_FIELDS


class TestParseParam:
    @pytest.mark.parametrize("raw", ["", None, "{}", '{"patch": {}}'])
    def test_empty_inputs_are_rejected(self, raw):
        with pytest.raises(OverrideError):
            parse_param(raw)

    def test_returns_patch_and_scope(self):
        patch, resource = parse_param(
            json.dumps({"patch": {"a": {"enabled": True}}, "resource": True})
        )

        assert patch == {"a": {"enabled": True}}
        assert resource is True
